"""Deep sequence forecasters (PyTorch, CPU): LSTM, GRU and a Transformer encoder.

PyTorch is optional (``uv sync --group deep``). Without it these models are listed as *needs integration* and
cannot run; nothing falls back silently to another model.

Training, identical for the three:

- input: the standardised look-back window [L, F]; output: the change of the target over each of the next H days
  (same target as every other forecaster in the lab);
- Adam, mean squared error, mini-batches shuffled by a seeded generator;
- early stopping on the validation windows (the latest training windows in time), keeping the best epoch;
- one CPU thread and PyTorch's deterministic algorithms, so the same seed gives the same model on the same
  machine and library versions.
"""

from __future__ import annotations

import importlib.util
import io
import math
import time
from typing import Any, Literal

import numpy as np
from pydantic import Field

from smartagri_core.registry import PluginKind, register
from smartagri_core.status import CapabilityStatus
from smartagri_core.ts.models import _P, Forecaster

TORCH = importlib.util.find_spec("torch") is not None
INSTALL = "PyTorch is not installed. Install it once with `uv sync --group deep` (about 200 MB on Windows)."
TORCH_REF = "Paszke et al., PyTorch: An Imperative Style, High-Performance Deep Learning Library, NeurIPS 2019."


class SeqParams(_P):
    hidden: int = Field(64, ge=4, le=512, description="Units in each recurrent layer (or model width).")
    layers: int = Field(1, ge=1, le=4)
    dropout: float = Field(0.1, ge=0, le=0.5, description="Between layers and before the output.")
    epochs: int = Field(60, ge=1, le=500, description="Most passes over the training windows.")
    patience: int = Field(8, ge=1, le=100, description="Stop after this many epochs without validation improvement.")
    batch_size: int = Field(256, ge=8, le=4096)
    learning_rate: float = Field(1e-3, gt=0, le=0.1)
    weight_decay: float = Field(0.0, ge=0, le=0.1)


class TransformerParams(SeqParams):
    hidden: int = Field(32, ge=8, le=512, description="Model width (d_model); must be divisible by heads.")
    layers: int = Field(2, ge=1, le=6)
    heads: int = Field(4, ge=1, le=16)


def _net(kind: str, L: int, F: int, H: int, p: Any) -> Any:
    import torch
    from torch import nn

    class Recurrent(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            cls = nn.LSTM if kind == "lstm" else nn.GRU
            self.rnn = cls(F, p.hidden, num_layers=p.layers, batch_first=True, dropout=p.dropout if p.layers > 1 else 0)
            self.drop = nn.Dropout(p.dropout)
            self.out = nn.Linear(p.hidden, H)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            y, _ = self.rnn(x)
            return self.out(self.drop(y[:, -1]))

    class Encoder(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.embed = nn.Linear(F, p.hidden)
            self.pos = nn.Parameter(torch.zeros(1, L, p.hidden))
            nn.init.normal_(self.pos, std=0.02)
            layer = nn.TransformerEncoderLayer(
                p.hidden, p.heads, dim_feedforward=2 * p.hidden, dropout=p.dropout, batch_first=True
            )
            self.enc = nn.TransformerEncoder(layer, p.layers, enable_nested_tensor=False)
            self.out = nn.Linear(p.hidden, H)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            z = self.enc(self.embed(x) + self.pos[:, : x.shape[1]])
            return self.out(z[:, -1])

    return Recurrent() if kind in ("lstm", "gru") else Encoder()


class _Seq(Forecaster):
    kind: Literal["lstm", "gru", "transformer"] = "lstm"

    def fit(self, X, D, Xv, Dv, seed):
        import torch

        if self.kind == "transformer" and self.p.hidden % self.p.heads:
            raise ValueError("Transformer width must be divisible by the number of heads")
        threads, det = torch.get_num_threads(), torch.are_deterministic_algorithms_enabled()
        torch.set_num_threads(1)
        torch.use_deterministic_algorithms(True)
        try:
            torch.manual_seed(seed)
            n, L, F = X.shape
            H = D.shape[1]
            net = _net(self.kind, L, F, H, self.p)
            opt = torch.optim.Adam(net.parameters(), lr=self.p.learning_rate, weight_decay=self.p.weight_decay)
            Xt, Dt = torch.from_numpy(np.ascontiguousarray(X)), torch.from_numpy(np.ascontiguousarray(D))
            Xvt, Dvt = torch.from_numpy(np.ascontiguousarray(Xv)), torch.from_numpy(np.ascontiguousarray(Dv))
            gen = torch.Generator().manual_seed(seed)
            best, best_state, stale, history = math.inf, None, 0, []
            t0 = time.perf_counter()
            for epoch in range(self.p.epochs):
                net.train()
                order = torch.randperm(n, generator=gen)
                total = 0.0
                for i in range(0, n, self.p.batch_size):
                    b = order[i : i + self.p.batch_size]
                    opt.zero_grad()
                    loss = torch.mean((net(Xt[b]) - Dt[b]) ** 2)
                    loss.backward()
                    opt.step()
                    total += float(loss.detach()) * len(b)
                net.eval()
                with torch.no_grad():
                    val = float(torch.mean((net(Xvt) - Dvt) ** 2)) if len(Xvt) else total / n
                history.append({"epoch": epoch + 1, "train_mse": total / n, "val_mse": val})
                if val < best - 1e-7:
                    best, stale = val, 0
                    best_state = {k: v.detach().clone() for k, v in net.state_dict().items()}
                else:
                    stale += 1
                    if stale >= self.p.patience:
                        break
            if best_state is not None:
                net.load_state_dict(best_state)
            net.eval()
            self.net = net
            self.history = history
            self.best_epoch = int(np.argmin([h["val_mse"] for h in history]) + 1)
            self.train_s = time.perf_counter() - t0
        finally:
            torch.set_num_threads(threads)
            torch.use_deterministic_algorithms(det)
        return self

    def predict(self, X):
        import torch

        threads = torch.get_num_threads()
        torch.set_num_threads(1)
        try:
            with torch.no_grad():
                return self.net(torch.from_numpy(np.ascontiguousarray(X, dtype=np.float32))).numpy()
        finally:
            torch.set_num_threads(threads)

    def size_bytes(self) -> int:
        import torch

        buf = io.BytesIO()
        torch.save(self.net.state_dict(), buf)
        return buf.tell()

    def parameters(self) -> int | None:
        return int(sum(p.numel() for p in self.net.parameters()))

    def info(self) -> dict[str, Any]:
        return {"epochs_run": len(self.history), "best_epoch": self.best_epoch}


def _reg(key: str, name: str, summary: str, params: type, description: str, references: list[str]):
    return register(
        kind=PluginKind.DEEP_MODEL,
        key=key,
        name=name,
        version="1.0.0",
        status=CapabilityStatus.IMPLEMENTED if TORCH else CapabilityStatus.NEEDS_INTEGRATION,
        summary=summary if TORCH else f"{summary} {INSTALL}",
        params=params,
        description=description + ("" if TORCH else f"\n\n{INSTALL}"),
        layers=["fog", "cloud"],
        phase=7,
        references=[TORCH_REF, *references],
        tags=["deep", "forecasting", "pytorch"],
        agri_applications=["soil moisture forecasting", "weather-driven irrigation planning"],
    )


_DESC = (
    "Reads the look-back window day by day and forecasts the change of the target for each of the next days from "
    "its final state. Trained on the CPU with early stopping; see the forecasting lab for the protocol."
)


@_reg(
    "lstm",
    "LSTM",
    "Long short-term memory network for time-series forecasting, e.g. soil moisture.",
    SeqParams,
    _DESC,
    ["Hochreiter & Schmidhuber, Long short-term memory, Neural Computation 9 (1997) 1735-1780."],
)
class LstmForecaster(_Seq):
    kind = "lstm"


@_reg(
    "gru",
    "GRU",
    "Gated recurrent unit network, a lighter recurrent model for time series.",
    SeqParams,
    _DESC,
    [
        "Cho et al., Learning phrase representations using RNN encoder-decoder for statistical machine translation, "
        "EMNLP 2014."
    ],
)
class GruForecaster(_Seq):
    kind = "gru"


@_reg(
    "transformer",
    "Transformer",
    "Self-attention encoder over the look-back window for time-series forecasting.",
    TransformerParams,
    "Embeds each day of the window, adds a learned position, applies self-attention encoder layers and forecasts the "
    "change of the target for each of the next days from the last day's representation. Trained on the CPU with "
    "early stopping.",
    ["Vaswani et al., Attention is all you need, NeurIPS 2017."],
)
class TransformerForecaster(_Seq):
    kind = "transformer"
