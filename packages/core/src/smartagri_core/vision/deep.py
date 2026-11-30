"""Deep image models for leaf photos (PyTorch and torchvision, CPU): a small CNN trained from scratch, and
ResNet-18 and EfficientNet-B0 pretrained on ImageNet, used frozen (embeddings + logistic regression) or with their
last stage fine-tuned.

PyTorch is optional (``uv sync --group deep``); without it these models are *needs integration* and refuse to run.
The pretrained weights are downloaded by torchvision from download.pytorch.org on first use (about 45 MB for
ResNet-18 and 21 MB for EfficientNet-B0) and cached in the user's PyTorch folder; their file names carry a hash of
their contents, which every result records.

Every model trains on one CPU thread with PyTorch's deterministic algorithms and a seeded generator, so the same seed
gives the same model on the same machine and library versions. Early stopping uses a seeded share of the training
fold (whole leaves when the collection marks them), never the test fold.
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import math
import time
import zipfile
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, register
from smartagri_core.status import CapabilityStatus
from smartagri_core.vision.features import load_image

TORCH = importlib.util.find_spec("torch") is not None and importlib.util.find_spec("torchvision") is not None
INSTALL = "PyTorch is not installed. Install it once with `uv sync --group deep` (about 200 MB on Windows)."
TORCH_REF = "Paszke et al., PyTorch: An Imperative Style, High-Performance Deep Learning Library, NeurIPS 2019."
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

BACKBONES: dict[str, dict[str, Any]] = {
    "resnet": {
        "name": "ResNet-18",
        "builder": "resnet18",
        "weights": "ResNet18_Weights",
        "dim": 512,
        "tail": "the last residual stage (layer4)",
        "reference": "He, Zhang, Ren & Sun, Deep residual learning for image recognition, CVPR 2016.",
    },
    "efficientnet": {
        "name": "EfficientNet-B0",
        "builder": "efficientnet_b0",
        "weights": "EfficientNet_B0_Weights",
        "dim": 1280,
        "tail": "the last two blocks (features 7 and 8)",
        "reference": "Tan & Le, EfficientNet: Rethinking model scaling for convolutional neural networks, ICML 2019.",
    },
}


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


@contextlib.contextmanager
def _deterministic():
    import torch

    threads, det = torch.get_num_threads(), torch.are_deterministic_algorithms_enabled()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    try:
        yield
    finally:
        torch.set_num_threads(threads)
        torch.use_deterministic_algorithms(det)


# --- images ----------------------------------------------------------------------------------------------------


def load_pixels(path: Path, members: list[str], size: int, progress: ProgressReporter = null_progress) -> np.ndarray:
    """Photos as uint8 [n, size, size, 3]."""
    out = np.zeros((len(members), size, size, 3), dtype=np.uint8)
    with zipfile.ZipFile(path) as zf:
        for i, m in enumerate(members):
            out[i] = np.round(load_image(zf.read(m), size) * 255).astype(np.uint8)
            if i % 50 == 0:
                progress((i + 1) / len(members), f"Loading photo {i + 1} of {len(members)}")
    return out


def _to_tensor(pix: np.ndarray, imagenet: bool) -> Any:
    import torch

    x = pix.astype(np.float32) / 255.0
    if imagenet:
        x = (x - IMAGENET_MEAN) / IMAGENET_STD
    return torch.from_numpy(np.ascontiguousarray(x.transpose(0, 3, 1, 2)))


# --- pretrained backbones --------------------------------------------------------------------------------------


def backbone(key: str) -> tuple[Any, Any, dict[str, Any]]:
    """(stem, tail, info): stem is frozen and cached; tail ends in a pooled embedding of ``dim`` values."""
    import torchvision
    from torch import nn

    spec = BACKBONES[key]
    weights = getattr(torchvision.models, spec["weights"]).IMAGENET1K_V1
    try:
        model = getattr(torchvision.models, spec["builder"])(weights=weights).eval()
    except Exception as e:  # noqa: BLE001 - no network or a blocked download
        raise ValueError(
            f"Could not load the pretrained {spec['name']} weights ({weights.url}). They are downloaded once from "
            f"download.pytorch.org; check the internet connection. ({type(e).__name__}: {e})"
        ) from e
    if key == "resnet":
        stem = nn.Sequential(
            model.conv1, model.bn1, model.relu, model.maxpool, model.layer1, model.layer2, model.layer3
        )
        tail = nn.Sequential(model.layer4, model.avgpool, nn.Flatten())
    else:
        stem = nn.Sequential(*model.features[:7])
        tail = nn.Sequential(*model.features[7:], model.avgpool, nn.Flatten())
    info = {
        "name": spec["name"],
        "weights": str(weights),
        "weights_url": weights.url,
        "weights_file": weights.url.rsplit("/", 1)[-1],
        "imagenet_top1": weights.meta.get("_metrics", {}).get("ImageNet-1K", {}).get("acc@1"),
        "parameters": int(sum(p.numel() for p in model.parameters())),
        "embedding": spec["dim"],
    }
    for m in (stem, tail):
        for prm in m.parameters():
            prm.requires_grad_(False)
    return stem.eval(), tail.eval(), info


def backbone_outputs(
    key: str, pixels: np.ndarray, keep_stem: bool, progress: ProgressReporter = null_progress, batch: int = 32
) -> tuple[np.ndarray, np.ndarray | None, dict[str, Any]]:
    """Embeddings [n, dim] of the frozen network, and (if asked) the stem outputs used to fine-tune the tail."""
    import torch

    stem, tail, info = backbone(key)
    embs, stems = [], []
    t0 = time.perf_counter()
    with _deterministic(), torch.no_grad():
        for i in range(0, len(pixels), batch):
            s = stem(_to_tensor(pixels[i : i + batch], imagenet=True))
            embs.append(tail(s).numpy())
            if keep_stem:
                stems.append(s.numpy().astype(np.float32))
            progress(
                min(1.0, (i + batch) / len(pixels)),
                f"{info['name']}: photo {min(i + batch, len(pixels))} of {len(pixels)}",
            )
    info["seconds_per_photo"] = (time.perf_counter() - t0) / max(1, len(pixels))
    return np.concatenate(embs), (np.concatenate(stems) if keep_stem else None), info


# --- training ---------------------------------------------------------------------------------------------------


def _val_split(n: int, groups: np.ndarray | None, share: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng([seed, 0x5A])
    units = groups if groups is not None else np.arange(n)
    uniq = np.array(sorted(set(units.tolist())), dtype=object)
    rng.shuffle(uniq)
    k = max(1, int(round(share * len(uniq))))
    val = np.isin(units, uniq[:k])
    if val.all() or not val.any():
        val = np.zeros(n, dtype=bool)
        val[rng.permutation(n)[: max(1, n // 10)]] = True
    return np.flatnonzero(~val), np.flatnonzero(val)


def _augment(x: Any, gen: Any) -> Any:
    """Random horizontal and vertical flips and quarter turns (a leaf has no up or down in these photos)."""
    import torch

    if torch.rand(1, generator=gen).item() < 0.5:
        x = torch.flip(x, dims=[3])
    if torch.rand(1, generator=gen).item() < 0.5:
        x = torch.flip(x, dims=[2])
    k = int(torch.randint(0, 4, (1,), generator=gen).item())
    return torch.rot90(x, k, dims=[2, 3]) if k else x


def train_net(
    net: Any,
    X: Any,
    y: np.ndarray,
    Xv: Any,
    yv: np.ndarray,
    p: Any,
    seed: int,
    augment: bool,
    param_groups: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Adam on cross-entropy with early stopping on the validation part; keeps the best epoch."""
    import torch

    gen = torch.Generator().manual_seed(seed)
    opt = torch.optim.Adam(param_groups or net.parameters(), lr=p.learning_rate, weight_decay=p.weight_decay)
    yt, yvt = torch.from_numpy(y.astype(np.int64)), torch.from_numpy(yv.astype(np.int64))
    loss_fn = torch.nn.CrossEntropyLoss()
    best, best_state, stale, history = math.inf, None, 0, []
    t0 = time.perf_counter()
    for epoch in range(p.epochs):
        net.train()
        order = torch.randperm(len(yt), generator=gen)
        total = 0.0
        for i in range(0, len(order), p.batch_size):
            b = order[i : i + p.batch_size]
            xb = X[b]
            if augment:
                xb = _augment(xb, gen)
            opt.zero_grad()
            loss = loss_fn(net(xb), yt[b])
            loss.backward()
            opt.step()
            total += float(loss.detach()) * len(b)
        net.eval()
        with torch.no_grad():
            val = float(loss_fn(net(Xv), yvt))
        history.append({"epoch": epoch + 1, "train_loss": total / len(yt), "val_loss": val})
        if val < best - 1e-6:
            best, stale = val, 0
            best_state = copy.deepcopy(net.state_dict())
        else:
            stale += 1
            if stale >= p.patience:
                break
    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()
    return {
        "epochs_run": len(history),
        "best_epoch": int(np.argmin([h["val_loss"] for h in history]) + 1),
        "train_s": time.perf_counter() - t0,
    }


def _predict(net: Any, X: Any, batch: int = 64) -> np.ndarray:
    import torch

    with torch.no_grad():
        return np.concatenate([torch.softmax(net(X[i : i + batch]), dim=1).numpy() for i in range(0, len(X), batch)])


def _state_bytes(net: Any) -> int:
    import torch

    buf = io.BytesIO()
    torch.save(net.state_dict(), buf)
    return buf.tell()


class ImageModel:
    """Base: ``representation`` names the input the lab must prepare; ``fit`` gets integer class labels."""

    representation = "pixels"

    def __init__(self, params: BaseModel) -> None:
        self.p = params

    def fit(self, X: np.ndarray, y: np.ndarray, groups: np.ndarray | None, n_classes: int, seed: int) -> ImageModel:
        raise NotImplementedError  # pragma: no cover

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        raise NotImplementedError  # pragma: no cover


# --- small CNN from scratch ----------------------------------------------------------------------------------


class CnnParams(_P):
    image_size: int = Field(96, ge=32, le=256, description="Photos are resized to this many pixels square.")
    width: int = Field(32, ge=8, le=128, description="Filters in the first layer; doubled in the next two.")
    dropout: float = Field(0.3, ge=0, le=0.8)
    epochs: int = Field(60, ge=1, le=500)
    patience: int = Field(10, ge=1, le=100, description="Stop after this many epochs without validation improvement.")
    batch_size: int = Field(32, ge=4, le=512)
    learning_rate: float = Field(1e-3, gt=0, le=0.1)
    weight_decay: float = Field(1e-4, ge=0, le=0.1)
    validation_share: float = Field(0.15, ge=0.05, le=0.4, description="Share of the training fold for early stopping.")
    augment: bool = Field(True, description="Random flips and quarter turns while training.")


def _cnn(k: int, p: CnnParams) -> Any:
    from torch import nn

    def block(i: int, o: int) -> list[Any]:
        return [nn.Conv2d(i, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(), nn.MaxPool2d(2)]

    w = p.width
    return nn.Sequential(
        *block(3, w),
        *block(w, 2 * w),
        *block(2 * w, 4 * w),
        *block(4 * w, 4 * w),
        nn.AdaptiveAvgPool2d(1),
        nn.Flatten(),
        nn.Dropout(p.dropout),
        nn.Linear(4 * w, k),
    )


class SmallCnn(ImageModel):
    representation = "pixels"

    def fit(self, X, y, groups, n_classes, seed):
        import torch

        with _deterministic():
            torch.manual_seed(seed)
            tr, va = _val_split(len(y), groups, self.p.validation_share, seed)
            self.net = _cnn(n_classes, self.p)
            Xt = _to_tensor(X, imagenet=False)
            self.training = train_net(self.net, Xt[tr], y[tr], Xt[va], y[va], self.p, seed, augment=self.p.augment)
        return self

    def predict_proba(self, X):
        with _deterministic():
            return _predict(self.net, _to_tensor(X, imagenet=False))

    def size_bytes(self) -> int:
        return _state_bytes(self.net)

    def parameters(self) -> int:
        return int(sum(p.numel() for p in self.net.parameters()))


# --- pretrained backbones: frozen or last stage fine-tuned ----------------------------------------------------


class BackboneParams(_P):
    mode: Literal["frozen", "fine_tune"] = Field(
        "frozen",
        description=(
            "frozen: the ImageNet network turns each photo into an embedding; a logistic regression is trained on it. "
            "fine_tune: the network's last stage and a new output layer are trained on the photos."
        ),
    )
    head_c: float = Field(1.0, gt=0, description="Frozen mode: inverse L2 penalty of the logistic regression.")
    epochs: int = Field(20, ge=1, le=200, description="Fine-tune mode.")
    patience: int = Field(5, ge=1, le=50)
    batch_size: int = Field(32, ge=4, le=256)
    learning_rate: float = Field(3e-4, gt=0, le=0.1)
    weight_decay: float = Field(1e-4, ge=0, le=0.1)
    validation_share: float = Field(0.15, ge=0.05, le=0.4)


class Pretrained(ImageModel):
    key = "resnet"

    @property
    def representation(self) -> str:  # type: ignore[override]
        return f"{self.key}_{'stem' if self.p.mode == 'fine_tune' else 'embedding'}"

    def fit(self, X, y, groups, n_classes, seed):
        if self.p.mode == "frozen":
            from sklearn.linear_model import LogisticRegression
            from sklearn.pipeline import make_pipeline
            from sklearn.preprocessing import StandardScaler

            self.head = make_pipeline(
                StandardScaler(), LogisticRegression(C=self.p.head_c, max_iter=3000, random_state=seed)
            ).fit(X, y)
            self.training = {}
            return self
        import torch
        from torch import nn

        with _deterministic():
            torch.manual_seed(seed)
            _, tail, info = backbone(self.key)
            for prm in tail.parameters():
                prm.requires_grad_(True)
            head = nn.Linear(info["embedding"], n_classes)
            self.net = nn.Sequential(tail, nn.Dropout(0.2), head)
            tr, va = _val_split(len(y), groups, self.p.validation_share, seed)
            Xt = torch.from_numpy(X)
            groups_ = [
                {"params": tail.parameters(), "lr": self.p.learning_rate},
                {"params": head.parameters(), "lr": self.p.learning_rate * 10},
            ]
            self.training = train_net(self.net, Xt[tr], y[tr], Xt[va], y[va], self.p, seed, False, groups_)
        return self

    def predict_proba(self, X):
        if self.p.mode == "frozen":
            return self.head.predict_proba(X)
        import torch

        with _deterministic():
            return _predict(self.net, torch.from_numpy(X))

    def size_bytes(self) -> int:
        """The trainable part only; the frozen backbone is reported separately."""
        import pickle

        return len(pickle.dumps(self.head)) if self.p.mode == "frozen" else _state_bytes(self.net)

    def parameters(self) -> int:
        if self.p.mode == "frozen":
            lr = self.head[-1]
            return int(lr.coef_.size + lr.intercept_.size)
        return int(sum(p.numel() for p in self.net.parameters()))


# --- registration -------------------------------------------------------------------------------------------------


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
        layers=["edge", "fog", "cloud"],
        phase=7,
        references=[TORCH_REF, *references],
        tags=["deep", "vision", "pytorch"],
        agri_applications=["leaf disease classification"],
    )


@_reg(
    "cnn",
    "CNN",
    "Small convolutional network trained from scratch on the leaf photos (CPU).",
    CnnParams,
    "Four convolution blocks (3x3 convolution, batch normalisation, ReLU, 2x2 max pooling) with 32, 64, 128 and 128 "
    "filters, global average pooling, dropout and a linear output. Trained with Adam on random flips and quarter "
    "turns, with early stopping on a seeded share of the training fold.",
    ["LeCun, Bottou, Bengio & Haffner, Gradient-based learning applied to document recognition, Proc. IEEE 86 (1998)."],
)
class CnnModel(SmallCnn):
    pass


_BB_DESC = (
    "ImageNet-pretrained {name} (torchvision weights, downloaded once). Frozen mode: each photo (224 px, ImageNet "
    "normalisation) becomes a {dim}-value embedding and a logistic regression is trained on it in each fold. Fine-tune "
    "mode: {tail} and a new output layer are trained on the photos with early stopping, the earlier layers frozen."
)


@_reg(
    "resnet",
    "ResNet",
    "ResNet-18 pretrained on ImageNet, used frozen or with its last stage fine-tuned, for leaf photos.",
    BackboneParams,
    _BB_DESC.format(**BACKBONES["resnet"]),
    [BACKBONES["resnet"]["reference"]],
)
class ResNetModel(Pretrained):
    key = "resnet"


@_reg(
    "efficientnet",
    "EfficientNet",
    "EfficientNet-B0 pretrained on ImageNet, used frozen or with its last blocks fine-tuned, for leaf photos.",
    BackboneParams,
    _BB_DESC.format(**BACKBONES["efficientnet"]),
    [BACKBONES["efficientnet"]["reference"]],
)
class EfficientNetModel(Pretrained):
    key = "efficientnet"
