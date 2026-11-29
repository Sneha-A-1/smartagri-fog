"""Federated learning strategies and the two reference points they are compared with.

Every strategy gets the same :class:`Context` (farms, test sets, initial weights, the seeded schedule of which
farms take part in each round, and the seeded SGD shuffles per farm and round), so differences between strategies
come only from the strategy. With ``mu = 0`` FedProx is exactly FedAvg (tested).

Communication is counted exactly from the number of parameters (4 bytes each, as float32 on the wire). Time is an
*estimate*, not a measurement: training costs about 6 floating-point operations per parameter per example
(forward and backward pass), divided by the stated device speed, plus transfer times at the stated link speeds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from sklearn.metrics import f1_score

from smartagri_core.fl.nn import Architecture, Params, average, predict_proba, sgd
from smartagri_core.registry import EmptyParams, PluginKind, register
from smartagri_core.status import CapabilityStatus

BYTES_PER_PARAM = 4
FLOPS_PER_PARAM_EXAMPLE = 6


@dataclass
class Farm:
    name: str
    X: np.ndarray
    Y: np.ndarray  # one-hot
    X_test: np.ndarray
    y_test: np.ndarray  # class indices
    fog: int = 0

    @property
    def n(self) -> int:
        return int(self.X.shape[0])


@dataclass
class Context:
    arch: Architecture
    farms: list[Farm]
    X_test: np.ndarray
    y_test: np.ndarray
    init: Params
    schedule: list[np.ndarray]  # farm indices taking part in each round
    rounds: int
    epochs: int
    batch: int
    lr: float
    l2: float
    seed: tuple[int, ...]  # base of every SGD shuffle: (seed, run)
    farm_mbps: float
    backhaul_mbps: float
    edge_gflops: float
    cloud_gflops: float
    fogs: int
    raw_bytes: list[int]  # each farm's training data, as float32 values

    def rng(self, rnd: int, farm: int) -> np.random.Generator:
        return np.random.default_rng([*self.seed, rnd, farm, 0x5D])

    @property
    def payload(self) -> int:
        return self.arch.size() * BYTES_PER_PARAM

    def compute_s(self, examples: int, gflops: float) -> float:
        return FLOPS_PER_PARAM_EXAMPLE * self.arch.size() * examples / (gflops * 1e9)

    def link_s(self, nbytes: float, mbps: float) -> float:
        return nbytes * 8 / (mbps * 1e6)


@dataclass
class History:
    accuracy: list[float] = field(default_factory=list)
    f1: list[float] = field(default_factory=list)
    log_loss: list[float] = field(default_factory=list)
    farm_bytes: list[float] = field(default_factory=list)  # cumulative, farm <-> fog links
    backhaul_bytes: list[float] = field(default_factory=list)  # cumulative, fog <-> cloud
    time_s: list[float] = field(default_factory=list)  # cumulative estimate
    per_farm: list[float] = field(default_factory=list)  # final accuracy on each farm's own test rows


def evaluate(p: Params, X: np.ndarray, y: np.ndarray, k: int) -> tuple[float, float, float]:
    P = predict_proba(p, X)
    pred = P.argmax(axis=1)
    acc = float((pred == y).mean())
    f1 = float(f1_score(y, pred, average="macro", labels=list(range(k)), zero_division=0))
    ll = float(-np.mean(np.log(P[np.arange(y.size), y] + 1e-12)))
    return acc, f1, ll


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Strategy:
    def __init__(self, params: BaseModel | None = None) -> None:
        self.p = params

    def run(self, ctx: Context) -> History:  # pragma: no cover - overridden
        raise NotImplementedError


def _record(h: History, ctx: Context, p: Params, farm_b: float, back_b: float, t: float) -> None:
    acc, f1, ll = evaluate(p, ctx.X_test, ctx.y_test, ctx.arch.classes)
    h.accuracy.append(acc)
    h.f1.append(f1)
    h.log_loss.append(ll)
    h.farm_bytes.append((h.farm_bytes[-1] if h.farm_bytes else 0.0) + farm_b)
    h.backhaul_bytes.append((h.backhaul_bytes[-1] if h.backhaul_bytes else 0.0) + back_b)
    h.time_s.append((h.time_s[-1] if h.time_s else 0.0) + t)


def _per_farm(ctx: Context, p: Params) -> list[float]:
    return [evaluate(p, f.X_test, f.y_test, ctx.arch.classes)[0] for f in ctx.farms]


def _meta(key: str, name: str, summary: str, params: type[BaseModel], refs: list[str], **kw: Any) -> Any:
    return register(
        kind=PluginKind.FEDERATED,
        key=key,
        name=name,
        version="1.0.0",
        status=CapabilityStatus.IMPLEMENTED,
        summary=summary,
        params=params,
        layers=kw.pop("layers", ["edge", "fog", "cloud"]),
        phase=7,
        references=refs,
        tags=["federated", "ml", *kw.pop("tags", [])],
        **kw,
    )


@_meta(
    "centralised",
    "Centralised training (reference)",
    "All farms upload their raw training data to the cloud, which trains one model. Best case, no privacy.",
    EmptyParams,
    [],
    layers=["cloud"],
    tags=["baseline"],
)
class Centralised(Strategy):
    def run(self, ctx: Context) -> History:
        X = np.vstack([f.X for f in ctx.farms])
        Y = np.vstack([f.Y for f in ctx.farms])
        h = History()
        # One-off upload of the raw data (farms in parallel on their own links, then the shared backhaul).
        up = sum(ctx.raw_bytes)
        t_up = max(ctx.link_s(b, ctx.farm_mbps) for b in ctx.raw_bytes) + ctx.link_s(up, ctx.backhaul_mbps)
        p = ctx.init
        for rnd in range(ctx.rounds):
            p, _ = sgd(p, X, Y, epochs=ctx.epochs, batch=ctx.batch, lr=ctx.lr, l2=ctx.l2, rng=ctx.rng(rnd, 1_000_000))
            t = ctx.compute_s(ctx.epochs * X.shape[0], ctx.cloud_gflops) + (t_up if rnd == 0 else 0.0)
            _record(h, ctx, p, up if rnd == 0 else 0.0, up if rnd == 0 else 0.0, t)
        h.per_farm = _per_farm(ctx, p)
        return h


@_meta(
    "local",
    "Local training only (reference)",
    "Each farm trains on its own data and shares nothing. Scored as the average farm model on the common test set.",
    EmptyParams,
    [],
    layers=["edge"],
    tags=["baseline"],
)
class LocalOnly(Strategy):
    def run(self, ctx: Context) -> History:
        models = [ctx.init] * len(ctx.farms)
        h = History()
        for rnd in range(ctx.rounds):
            models = [
                sgd(m, f.X, f.Y, epochs=ctx.epochs, batch=ctx.batch, lr=ctx.lr, l2=ctx.l2, rng=ctx.rng(rnd, j))[0]
                for j, (m, f) in enumerate(zip(models, ctx.farms, strict=True))
            ]
            scores = [evaluate(m, ctx.X_test, ctx.y_test, ctx.arch.classes) for m in models]
            h.accuracy.append(float(np.mean([s[0] for s in scores])))
            h.f1.append(float(np.mean([s[1] for s in scores])))
            h.log_loss.append(float(np.mean([s[2] for s in scores])))
            t = max(ctx.compute_s(ctx.epochs * f.n, ctx.edge_gflops) for f in ctx.farms)
            h.farm_bytes.append(0.0)
            h.backhaul_bytes.append(0.0)
            h.time_s.append((h.time_s[-1] if h.time_s else 0.0) + t)
        h.per_farm = [
            evaluate(m, f.X_test, f.y_test, ctx.arch.classes)[0] for m, f in zip(models, ctx.farms, strict=True)
        ]
        return h


def _client_round(ctx: Context, rnd: int, j: int, start: Params, mu: float) -> tuple[Params, float]:
    f = ctx.farms[j]
    p, _ = sgd(
        start,
        f.X,
        f.Y,
        epochs=ctx.epochs,
        batch=ctx.batch,
        lr=ctx.lr,
        l2=ctx.l2,
        rng=ctx.rng(rnd, j),
        mu=mu,
        anchor=start,
    )
    t = ctx.compute_s(ctx.epochs * f.n, ctx.edge_gflops) + ctx.link_s(2 * ctx.payload, ctx.farm_mbps)
    return p, t


class FedAvgParams(_P):
    pass


def _fedavg_run(ctx: Context, mu: float) -> History:
    p = ctx.init
    h = History()
    for rnd, chosen in enumerate(ctx.schedule):
        updates, times = [], []
        for j in chosen:
            q, t = _client_round(ctx, rnd, int(j), p, mu)
            updates.append(q)
            times.append(t)
        p = average(updates, [ctx.farms[int(j)].n for j in chosen])
        traffic = 2 * ctx.payload * len(chosen)  # download + upload per farm, through the fog to the cloud
        t = max(times) + ctx.link_s(traffic, ctx.backhaul_mbps)
        _record(h, ctx, p, traffic, traffic, t)
    h.per_farm = _per_farm(ctx, p)
    return h


@_meta(
    "fedavg",
    "FedAvg",
    "Farms train locally for a few epochs; the cloud averages their weights, weighted by rows (McMahan et al. 2017).",
    FedAvgParams,
    ["McMahan et al., Communication-efficient learning of deep networks from decentralized data, AISTATS 2017."],
)
class FedAvg(Strategy):
    def run(self, ctx: Context) -> History:
        return _fedavg_run(ctx, 0.0)


class FedProxParams(_P):
    mu: float = Field(0.01, ge=0, le=10, description="Strength of the pull towards the global model.")


@_meta(
    "fedprox",
    "FedProx",
    "FedAvg with a proximal term that keeps each farm's update close to the global model (Li et al. 2020).",
    FedProxParams,
    ["Li et al., Federated optimization in heterogeneous networks, MLSys 2020."],
)
class FedProx(Strategy):
    def run(self, ctx: Context) -> History:
        return _fedavg_run(ctx, self.p.mu)


class HierParams(_P):
    period: int = Field(5, ge=1, le=100, description="The cloud averages the fog models every this many rounds.")


@_meta(
    "hierfavg",
    "Hierarchical FedAvg (fog)",
    "Fog nodes average their farms every round; the cloud averages the fog models every few rounds (Liu et al. 2020).",
    HierParams,
    ["Liu et al., Client-edge-cloud hierarchical federated learning, IEEE ICC 2020."],
    tags=["fog"],
)
class HierFedAvg(Strategy):
    def run(self, ctx: Context) -> History:
        G = max(1, min(ctx.fogs, len(ctx.farms)))
        fog_models = [ctx.init] * G
        fog_rows = [sum(f.n for f in ctx.farms if f.fog == g) for g in range(G)]
        h = History()
        for rnd, chosen in enumerate(ctx.schedule):
            times = []
            new_models = list(fog_models)
            for g in range(G):
                mine = [int(j) for j in chosen if ctx.farms[int(j)].fog == g]
                if not mine:
                    continue
                ups = []
                for j in mine:
                    q, t = _client_round(ctx, rnd, j, fog_models[g], 0.0)
                    ups.append(q)
                    times.append(t)
                new_models[g] = average(ups, [ctx.farms[j].n for j in mine])
            fog_models = new_models
            farm_traffic = 2 * ctx.payload * len(chosen)
            back = 0.0
            if (rnd + 1) % self.p.period == 0 or rnd == ctx.rounds - 1:
                glob = average(fog_models, [max(r, 1) for r in fog_rows])
                fog_models = [glob] * G
                back = 2 * ctx.payload * G
            t = (max(times) if times else 0.0) + ctx.link_s(back, ctx.backhaul_mbps)
            # Scored as the model the cloud would hold if it averaged the fog models now.
            _record(h, ctx, average(fog_models, [max(r, 1) for r in fog_rows]), farm_traffic, back, t)
        h.per_farm = _per_farm(ctx, average(fog_models, [max(r, 1) for r in fog_rows]))
        return h
