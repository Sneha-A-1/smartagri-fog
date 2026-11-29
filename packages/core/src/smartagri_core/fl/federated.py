"""Federated learning lab: compare federated strategies with centralised and local training on a registered dataset.

Protocol, identical for every strategy within a run:

1. the rows are split across farms (by a column, at random, or non-IID by Dirichlet label shares), and each farm
   keeps a seeded share of its rows as its test set; the union of these is the common test set;
2. imputation, one-hot encoding and standardisation are fitted on the union of the farms' training rows. That is
   exactly what aggregating each farm's counts, sums, sums of squares and category names would give, so no raw
   rows need to move for it (the shared category names are a small disclosure, noted in the result);
3. all strategies start from the same initial weights, follow the same seeded schedule of participating farms,
   and use the same seeded SGD shuffles per farm and round;
4. the whole run is repeated with ``runs`` different seeds (new split, initial weights and schedule), and the final
   metrics are compared with the Friedman test and Holm-corrected Wilcoxon tests, paired by run.

Classification targets only. The models are softmax regression or a small MLP in numpy (see :mod:`.nn`).
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Any, Literal

import numpy as np
from pydantic import Field, model_validator

from smartagri_core import __version__
from smartagri_core.fl.nn import Architecture
from smartagri_core.fl.partition import by_column, dirichlet, iid, split_clients
from smartagri_core.fl.strategies import BYTES_PER_PARAM, Context, Farm, History
from smartagri_core.ml.data import TabularParams, column_values, dataset_info, label_text, preprocessor
from smartagri_core.ml.lab import MlLabParams, prepare
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, PluginNotFoundError, get_registry, register
from smartagri_core.stats import compare, summarize
from smartagri_core.status import CapabilityStatus

FINAL_METRICS = {
    "accuracy": ("Accuracy", True),
    "f1": ("Macro F1", True),
    "log_loss": ("Log loss", False),
    "worst_farm": ("Worst farm accuracy", True),
    "farm_spread": ("Spread of farm accuracy (SD)", False),
    "farm_mb": ("Farm-fog traffic (MB)", False),
    "backhaul_mb": ("Fog-cloud traffic (MB)", False),
    "time_s": ("Estimated training time (s)", False),
}
TESTED = ["accuracy", "f1", "worst_farm"]


class FederatedParams(TabularParams):
    target: str = Field("", description="Class column to predict.")
    partition: Literal["column", "iid", "dirichlet"] = Field(
        "dirichlet", description="How rows are split across farms."
    )
    partition_column: str | None = Field(None, description="For 'column': one farm per value (for example field).")
    farms: int = Field(10, ge=2, le=100, description="Number of farms for 'iid' and 'dirichlet'.")
    alpha: float = Field(0.5, gt=0, le=100, description="Dirichlet concentration: small = very uneven class mix.")
    min_rows: int = Field(10, ge=2, le=1000, description="Fewest rows a farm needs.")
    test_share: float = Field(0.25, ge=0.1, le=0.5, description="Share of each farm's rows kept for testing.")
    strategies: list[str] = Field(
        default_factory=lambda: ["centralised", "local", "fedavg", "fedprox", "hierfavg"], min_length=1
    )
    strategy_params: dict[str, dict[str, Any]] = Field(default_factory=dict)
    model: Literal["logistic", "mlp"] = Field("logistic", description="Softmax regression or a one-hidden-layer MLP.")
    hidden: int = Field(32, ge=4, le=512)
    rounds: int = Field(30, ge=1, le=500)
    local_epochs: int = Field(2, ge=1, le=50)
    batch: int = Field(32, ge=1, le=4096)
    lr: float = Field(0.1, gt=0, le=10)
    l2: float = Field(1e-4, ge=0, le=1)
    client_fraction: float = Field(1.0, gt=0, le=1, description="Share of farms taking part in each round.")
    fog_nodes: int = Field(3, ge=1, le=50, description="Fog nodes for the hierarchical strategy (farms spread evenly).")
    farm_mbps: float = Field(2.0, gt=0, description="Farm-to-fog link speed (assumed).")
    backhaul_mbps: float = Field(20.0, gt=0, description="Fog-to-cloud link speed, shared (assumed).")
    edge_gflops: float = Field(1.0, gt=0, description="Effective speed of a farm device in GFLOP/s (assumed).")
    cloud_gflops: float = Field(50.0, gt=0, description="Effective cloud speed in GFLOP/s (assumed).")
    target_share: float = Field(0.95, gt=0, le=1, description="'Rounds to target': this share of centralised accuracy.")
    runs: int = Field(10, ge=1, le=50, description="Repetitions with different seeds.")

    @model_validator(mode="after")
    def _check(self) -> FederatedParams:
        reg = get_registry()
        reg.ensure_loaded()
        if len(set(self.strategies)) != len(self.strategies):
            raise ValueError("Each strategy may appear only once")
        for s in self.strategies:
            try:
                reg.get(f"federated:{s}")
            except (KeyError, PluginNotFoundError):
                raise ValueError(f"Unknown federated strategy: {s}") from None
        mu = float((self.strategy_params.get("fedprox") or {}).get("mu", 0.01))
        if "fedprox" in self.strategies and self.lr * mu >= 1:
            raise ValueError("For FedProx, learning rate x mu must be below 1, or the updates diverge")
        if self.partition == "column" and not self.partition_column:
            raise ValueError("Choose the column that names the farm")
        if self.target and self.target == self.partition_column:
            raise ValueError("The farm column cannot be the target")
        return self


def _one_hot(y: np.ndarray, k: int) -> np.ndarray:
    Y = np.zeros((y.size, k))
    Y[np.arange(y.size), y] = 1.0
    return Y


@register(
    kind=PluginKind.ANALYSIS,
    key="federated",
    name="Federated learning lab",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Compares FedAvg, FedProx and fog-hierarchical FedAvg with centralised and local training across farms.",
    description=(
        "Splits a registered dataset across simulated farms (by a column, IID, or non-IID by Dirichlet label shares), "
        "runs every strategy on identical splits, initial weights, schedules and SGD shuffles, and reports accuracy "
        "per round, best and worst farm, exact traffic on the farm-fog and fog-cloud links, and estimated training "
        "time, with repeated seeded runs and Friedman/Wilcoxon tests."
    ),
    params=FederatedParams,
    layers=["edge", "fog", "cloud"],
    inputs=["A registered tabular dataset with a class column"],
    outputs=[
        "Accuracy per round",
        "Per-farm accuracy",
        "Traffic per link",
        "Estimated time",
        "Tests between strategies",
    ],
    references=[
        "McMahan et al., Communication-efficient learning of deep networks from decentralized data, AISTATS 2017.",
        "Hsu, Qi & Brown, Measuring the effects of non-identical data distribution for federated visual "
        "classification, arXiv:1909.06335 (2019).",
    ],
    phase=7,
    tags=["federated", "ml", "analysis"],
)
class FederatedLab:
    def __init__(self, params: FederatedParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        reg = get_registry()
        progress(0.01, "Reading the dataset")
        from smartagri_core.ml.data import load_source

        table, _ = load_source(p.source)
        features = p.features or [c for c in table.columns if c not in (p.target, p.partition_column)]
        features = [f for f in features if f != p.partition_column]
        lab = MlLabParams(
            source=p.source,
            target=p.target,
            task="classification",
            features=features,
            folds=2,
            impute="mean",
            scaling="standard",
        )
        prep = prepare(lab)
        classes = prep.classes
        k = len(classes)
        y_all = np.array([classes.index(v) for v in prep.y])
        X_raw = prep.frame.X
        n = X_raw.shape[0]
        notes = list(prep.notes)
        if p.partition_column:
            farm_of = column_values(table, p.partition_column)
            col_values = ["(missing)" if farm_of[i] is None else label_text(farm_of[i]) for i in prep.frame.keep]
        names = {s: reg.get(f"federated:{s}").name for s in p.strategies}
        strategies = {s: reg.create(f"federated:{s}", p.strategy_params.get(s) or {}) for s in p.strategies}
        histories: dict[str, list[History]] = {s: [] for s in p.strategies}
        partitions: list[dict[str, Any]] = []
        arch_size = 0
        for r in range(p.runs):
            rng = np.random.default_rng([p.seed, r, 0xF1])
            if p.partition == "column":
                parts, dropped = by_column(col_values, p.min_rows + 1)
                if r == 0 and dropped:
                    notes.append(
                        f"Farms with fewer than {p.min_rows + 1} rows were left out: {', '.join(dropped[:10])}."
                    )
                if len(parts) < 2:
                    raise ValueError(f"'{p.partition_column}' gives fewer than two farms with enough rows")
            elif p.partition == "iid":
                parts = iid(n, p.farms, rng)
            else:
                parts = dirichlet(y_all, p.farms, p.alpha, rng, p.min_rows + 1)
            clients = split_clients(parts, p.test_share, rng)
            train_rows = np.concatenate([c.train for c in clients])
            pre = preprocessor(prep.frame, "mean", "standard").fit(X_raw[train_rows])
            Xp = pre.transform(X_raw)
            G = max(1, min(p.fog_nodes, len(clients)))
            farms = [
                Farm(c.name, Xp[c.train], _one_hot(y_all[c.train], k), Xp[c.test], y_all[c.test], fog=j % G)
                for j, c in enumerate(clients)
            ]
            arch = Architecture(p.model, Xp.shape[1], k, p.hidden)
            arch_size = arch.size()
            m = max(1, int(round(p.client_fraction * len(farms))))
            sched_rng = np.random.default_rng([p.seed, r, 0xF2])
            schedule = [np.sort(sched_rng.choice(len(farms), m, replace=False)) for _ in range(p.rounds)]
            test_rows = np.concatenate([c.test for c in clients])
            ctx = Context(
                arch=arch,
                farms=farms,
                X_test=Xp[test_rows],
                y_test=y_all[test_rows],
                init=arch.init(np.random.default_rng([p.seed, r, 0xF3])),
                schedule=schedule,
                rounds=p.rounds,
                epochs=p.local_epochs,
                batch=p.batch,
                lr=p.lr,
                l2=p.l2,
                seed=(p.seed, r),
                farm_mbps=p.farm_mbps,
                backhaul_mbps=p.backhaul_mbps,
                edge_gflops=p.edge_gflops,
                cloud_gflops=p.cloud_gflops,
                fogs=G,
                raw_bytes=[int(f.n * X_raw.shape[1] * BYTES_PER_PARAM) for f in farms],
            )
            if r == 0:
                partitions.append(
                    {
                        "farms": [f.name for f in farms],
                        "fog": [f.fog for f in farms],
                        "train_rows": [f.n for f in farms],
                        "test_rows": [int(f.y_test.size) for f in farms],
                        "class_counts": [
                            [int(v) for v in np.bincount(np.concatenate([f.Y.argmax(axis=1), f.y_test]), minlength=k)]
                            for f in farms
                        ],
                    }
                )
            for s in p.strategies:
                histories[s].append(strategies[s].run(ctx))
                progress(
                    0.02 + 0.93 * (r * len(p.strategies) + p.strategies.index(s) + 1) / (p.runs * len(p.strategies)),
                    f"Run {r + 1} of {p.runs}: {names[s]}",
                )

        finals: dict[str, dict[str, list[float]]] = {s: {m: [] for m in FINAL_METRICS} for s in p.strategies}
        for s in p.strategies:
            for h in histories[s]:
                f = finals[s]
                f["accuracy"].append(h.accuracy[-1])
                f["f1"].append(h.f1[-1])
                f["log_loss"].append(h.log_loss[-1])
                f["worst_farm"].append(float(min(h.per_farm)))
                f["farm_spread"].append(float(np.std(h.per_farm)))
                f["farm_mb"].append(h.farm_bytes[-1] / 1e6)
                f["backhaul_mb"].append(h.backhaul_bytes[-1] / 1e6)
                f["time_s"].append(h.time_s[-1])
        target = None
        if "centralised" in histories:
            target = {
                s: [
                    self._to_target(h, c.accuracy[-1] * p.target_share)
                    for h, c in zip(histories[s], histories["centralised"], strict=True)
                ]
                for s in p.strategies
            }
        curves = {
            s: {
                "accuracy": [summarize([h.accuracy[i] for h in histories[s]]) for i in range(p.rounds)],
                "backhaul_mb": [
                    float(np.mean([h.backhaul_bytes[i] for h in histories[s]])) / 1e6 for i in range(p.rounds)
                ],
                "farm_mb": [float(np.mean([h.farm_bytes[i] for h in histories[s]])) / 1e6 for i in range(p.rounds)],
                "time_s": [float(np.mean([h.time_s[i] for h in histories[s]])) for i in range(p.rounds)],
            }
            for s in p.strategies
        }
        tests = None
        if len(p.strategies) >= 2 and p.runs >= 2:
            tests = {m: compare({s: finals[s][m] for s in p.strategies}, FINAL_METRICS[m][1]) for m in TESTED}
        if p.runs < 6 and len(p.strategies) >= 2:
            notes.append(f"With {p.runs} runs the paired tests cannot reach significance; use 10 or more.")
        notes.append(
            "Preprocessing was fitted on the union of the farms' training rows, which equals aggregating their counts, "
            "sums and sums of squares; the farms would still share their category names."
        )
        notes.append(
            "Traffic is exact (parameters x 4 bytes); times are estimates from the assumed device and link speeds, "
            "not measurements."
        )
        if p.partition == "column" and p.partition_column:
            notes.append(f"One farm per value of '{p.partition_column}'; that column was not used as an input.")
        per_farm = (
            {
                s: [float(np.mean([h.per_farm[j] for h in histories[s]])) for j in range(len(histories[s][0].per_farm))]
                for s in p.strategies
            }
            if p.partition == "column"
            else {s: histories[s][0].per_farm for s in p.strategies}
        )
        best = max(p.strategies, key=lambda s: summarize(finals[s]["accuracy"])["mean"])
        return {
            "kind": "federated.benchmark",
            "title": f"Federated learning: predicting {p.target}",
            "data_origin": p.source.origin if p.source else "real",
            "simulated": ["time_s"],
            "dataset": dataset_info(p.source, prep.digest, prep.table),  # type: ignore[arg-type]
            "params": p.model_dump(mode="json", exclude={"source"}),
            "data": prep.frame.describe(),
            "target": p.target,
            "classes": classes,
            "class_counts": dict(sorted(Counter(prep.y.tolist()).items())),
            "names": names,
            "model": {"kind": p.model, "parameters": arch_size, "payload_bytes": arch_size * BYTES_PER_PARAM},
            "metrics": {m: {"label": lab_, "higher_is_better": hib} for m, (lab_, hib) in FINAL_METRICS.items()},
            "table": {s: {m: summarize(v) for m, v in finals[s].items()} for s in p.strategies},
            "values": finals,
            "rounds_to_target": (
                {
                    s: {
                        "values": v,
                        "reached": sum(x is not None for x in v),
                        "summary": summarize([x for x in v if x is not None])
                        if any(x is not None for x in v)
                        else None,
                    }
                    for s, v in target.items()
                }
                if target
                else None
            ),
            "curves": curves,
            "per_farm": per_farm,
            "partition": partitions[0],
            "tests": tests,
            "notes": notes,
            "summary": {
                "farms": len(partitions[0]["farms"]),
                "runs": p.runs,
                "best": names[best],
                "accuracy": summarize(finals[best]["accuracy"])["mean"],
            },
            "provenance": {"smartagri_core": __version__, "numpy": np.__version__, "dataset_sha256": prep.digest},
            "runtime_s": time.perf_counter() - t0,
        }

    @staticmethod
    def _to_target(h: History, goal: float) -> int | None:
        for i, a in enumerate(h.accuracy):
            if a >= goal - 1e-12:
                return i + 1
        return None
