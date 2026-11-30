"""Edge profiling: accuracy, size, latency and memory of models and their compressed versions.

Accuracy comes from seeded repeated cross-validation, with the compressed versions scored on exactly the same
folds as the full model (paired, corrected resampled t-test, Holm-corrected within each model). Size, latency
and memory are measured on this computer for models fitted on all rows. Timings vary between runs; everything
else is deterministic for a given seed.
"""

from __future__ import annotations

import time
import tracemalloc
import warnings
import zipfile
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field, model_validator
from sklearn.base import clone
from sklearn.exceptions import ConvergenceWarning
from sklearn.metrics import f1_score, root_mean_squared_error

from smartagri_core import __version__
from smartagri_core.edge.compress import COMPRESSION_NOTE, variants
from smartagri_core.edge.host import calibrate, host_info
from smartagri_core.ml.lab import METRICS, PRIMARY, MlLabParams, Prepared, _exists, _pipeline, prepare, splits_for
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, get_registry, register
from smartagri_core.stats import corrected_ttest, cv_summary, holm
from smartagri_core.status import CapabilityStatus
from smartagri_core.vision.lab import CropHealthParams, prepare_images

DEFAULT_EDGE = {
    "classification": ["logistic_regression", "decision_tree", "random_forest", "hist_gradient_boosting", "knn", "mlp"],
    "regression": ["ridge", "decision_tree", "random_forest", "hist_gradient_boosting", "knn", "mlp"],
}
ROW_POOL = 50


class DeviceBudget(BaseModel):
    name: str = Field("", max_length=80, description="Device, for example 'Raspberry Pi 4, 2 GB'.")
    ram_mb: float | None = Field(None, gt=0, description="Memory available to the model (MiB).")
    storage_mb: float | None = Field(None, gt=0, description="Storage available for the model file (MiB).")
    latency_ms: float | None = Field(None, gt=0, description="Longest acceptable time for one prediction.")
    slowdown: float = Field(1.0, gt=0, le=1000, description="How many times slower than this computer.")
    slowdown_source: Literal["none", "measured", "assumed"] = Field(
        "none", description="measured: from `smartagri edge calibrate` on the device; assumed: your estimate."
    )

    @model_validator(mode="after")
    def _source(self) -> DeviceBudget:
        if self.slowdown != 1.0 and self.slowdown_source == "none":
            raise ValueError("Say whether the slowdown factor was measured on the device or assumed")
        return self


class Measure(BaseModel):
    rounds: int = Field(5, ge=2, le=20, description="Timing rounds (spread between rounds is reported).")
    calls: int = Field(100, ge=10, le=2000, description="Single-row predictions per round.")
    batch: int = Field(256, ge=8, le=10_000, description="Rows per batch for throughput.")
    compress: bool = Field(True, description="Also profile compressed versions.")
    device: DeviceBudget | None = Field(None, description="Check every version against a device's limits.")


class EdgeProfileParams(Measure, MlLabParams):
    folds: int = Field(5, ge=2, le=20, description="Folds per repetition (accuracy).")
    repeats: int = Field(2, ge=1, le=20, description="Repetitions with differently seeded folds (accuracy).")
    importance: bool = False


class EdgeImageProfileParams(Measure, CropHealthParams):
    models: list[str] = Field(
        default_factory=lambda: ["logistic_regression", "random_forest", "hist_gradient_boosting", "mlp"],
        min_length=1,
        max_length=12,
    )
    repeats: int = Field(2, ge=1, le=20)
    importance: bool = False
    photos: int = Field(40, ge=5, le=500, description="Photos timed through the measurement pipeline.")


# --- measurement -------------------------------------------------------------------------------------------


def _interleaved(fns: list[Any], one_round: Any, rounds: int) -> list[list[float]]:
    """Run ``one_round(fn)`` for every version in turn, round after round, so drift in the machine's speed
    (other programs, power management) affects all versions alike instead of whichever ran last."""
    out: list[list[float]] = [[] for _ in fns]
    for _ in range(rounds):
        for k, fn in enumerate(fns):
            out[k].append(one_round(fn))
    return out


def _latencies(fns: list[Any], rows: np.ndarray, rounds: int, calls: int, cap_s: float = 0.5) -> list[dict[str, Any]]:
    """Single-row prediction time of each version: median and 95th percentile of all calls, and the range of the
    per-round medians (how much the measurement itself moves)."""
    samples: list[list[int]] = [[] for _ in fns]
    for fn in fns:
        fn(rows[:1])  # warm-up

    def one_round(k: int) -> float:
        fn, t = fns[k], []
        start = time.perf_counter()
        for i in range(calls):
            j = i % len(rows)
            x = rows[j : j + 1]
            t0 = time.perf_counter_ns()
            fn(x)
            t.append(time.perf_counter_ns() - t0)
            if len(t) >= 10 and time.perf_counter() - start > cap_s:
                break
        samples[k] += t
        return float(np.median(t)) / 1000.0

    medians = _interleaved(list(range(len(fns))), one_round, rounds)
    out = []
    for k in range(len(fns)):
        arr = np.asarray(samples[k], dtype=float) / 1000.0
        out.append(
            {
                "median_us": round(float(np.median(arr)), 2),
                "p95_us": round(float(np.percentile(arr, 95)), 2),
                "round_min_us": round(min(medians[k]), 2),
                "round_max_us": round(max(medians[k]), 2),
                "calls": int(arr.size),
                "rounds": rounds,
            }
        )
    return out


def _throughputs(fns: list[Any], X: np.ndarray, batch: int, rounds: int, cap_s: float = 0.2) -> list[dict[str, Any]]:
    Xb = X[np.arange(batch) % len(X)]
    for fn in fns:
        fn(Xb)

    def one_round(fn: Any) -> float:
        n, start = 0, time.perf_counter()
        while True:
            fn(Xb)
            n += 1
            el = time.perf_counter() - start
            if el > cap_s:
                return n * batch / el

    rates = _interleaved(fns, one_round, rounds)
    return [{"rows_per_s": round(float(np.median(r)), 1), "batch": batch, "rounds": rounds} for r in rates]


def _memory(predict, X: np.ndarray, batch: int) -> float:
    Xb = X[np.arange(batch) % len(X)]
    tracemalloc.start()
    try:
        predict(Xb)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return round(peak / 1024.0, 1)


def _metric(task: str, y: np.ndarray, pred: np.ndarray) -> float:
    if task == "classification":
        return float(f1_score(y, pred, average="macro", zero_division=0))
    return float(root_mean_squared_error(y.astype(float), np.asarray(pred, dtype=float)))


def _fits(v: dict[str, Any], dev: DeviceBudget | None) -> dict[str, Any] | None:
    if dev is None:
        return None
    lat_ms = v["latency"]["median_us"] / 1000.0 * dev.slowdown
    p95_ms = v["latency"]["p95_us"] / 1000.0 * dev.slowdown
    size_mb = v["size_bytes"] / 2**20
    mem_mb = size_mb + v["peak_kb"] / 1024.0
    checks = {
        "latency": None if dev.latency_ms is None else lat_ms <= dev.latency_ms,
        "storage": None if dev.storage_mb is None else size_mb <= dev.storage_mb,
        "ram": None if dev.ram_mb is None else mem_mb <= dev.ram_mb,
    }
    known = [c for c in checks.values() if c is not None]
    return {
        "latency_ms": round(lat_ms, 4),
        "p95_ms": round(p95_ms, 4),
        "size_mb": round(size_mb, 4),
        "memory_mb": round(mem_mb, 4),
        **checks,
        "fits": all(known) if known else None,
    }


# --- profiling -----------------------------------------------------------------------------------------------


def _fit(pipe: Any, X: np.ndarray, y: np.ndarray, warned: set[str], name: str) -> Any:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        pipe.fit(X, y)
    if any(issubclass(w.category, ConvergenceWarning) for w in caught):
        warned.add(name)
    return pipe


def _versions(pipe: Any, X: np.ndarray, y: np.ndarray, p: Any) -> list[Any]:
    if not p.compress:
        from smartagri_core.edge.compress import Variant, _size

        return [Variant("full", "Full model", "as trained", pipe.predict, _size(pipe))]
    return variants(pipe, X, y, p.seed)


def profile_models(
    prep: Prepared, p: Any, progress: ProgressReporter, lo: float = 0.05, hi: float = 0.95
) -> dict[str, Any]:
    task, X, y = prep.task, prep.frame.X, prep.y
    kind = "classifier" if task == "classification" else "regressor"
    models = list(p.models or DEFAULT_EDGE[task])
    missing = [m for m in models if not _exists(kind, m)]
    if missing:
        raise ValueError(f"Not available as a {kind}: {', '.join(missing)} (the target makes this a {task} task)")
    reg = get_registry()
    names = {m: reg.get(f"{kind}:{m}").name for m in models}
    metric = PRIMARY[task]
    higher = METRICS[metric][1]
    splits = splits_for(prep, p.folds, p.repeats, p.seed)
    ratio = 1.0 / (p.folds - 1)
    scores: dict[str, dict[str, list[float]]] = {m: {} for m in models}
    labels: dict[str, dict[str, tuple[str, str]]] = {m: {} for m in models}
    total = len(splits) * len(models)
    done = 0
    span = hi - lo
    warned: set[str] = set()
    for tr, te in splits:
        for m in models:
            pipe = _fit(clone(_pipeline(prep, p, kind, m)), X[tr], y[tr], warned, names[m])
            vs = _versions(pipe, X[tr], y[tr], p)
            for v in vs:
                scores[m].setdefault(v.key, []).append(_metric(task, y[te], v.predict(X[te])))
                labels[m][v.key] = (v.label, v.method)
            done += 1
            progress(lo + span * 0.6 * done / total, f"Accuracy: fold {done} of {total} ({names[m]})")
    rows_pool = X[: min(ROW_POOL, len(X))]
    out_models = []
    for k, m in enumerate(models):
        progress(lo + span * (0.6 + 0.4 * k / len(models)), f"Timing {names[m]} on this computer")
        t0 = time.perf_counter()
        pipe = _fit(clone(_pipeline(prep, p, kind, m)), X, y, warned, names[m])
        fit_s = time.perf_counter() - t0
        vs = _versions(pipe, X, y, p)
        prep_step = pipe[:-1]
        lats = _latencies([v.predict for v in vs] + [prep_step.transform], rows_pool, p.rounds, p.calls)
        prep_lat = lats.pop()
        thrs = _throughputs([v.predict for v in vs], X, p.batch, p.rounds)
        full = scores[m]["full"]
        others = [v for v in vs if v.key != "full" and v.key in scores[m]]
        tests = [corrected_ttest(scores[m][v.key], full, ratio) for v in others]
        p_holm = dict(zip([v.key for v in others], holm([t[1] for t in tests]) if tests else [], strict=True))
        rows = []
        for v, lat, thr in zip(vs, lats, thrs, strict=True):
            s = scores[m].get(v.key, [])
            row: dict[str, Any] = {
                "key": v.key,
                "label": labels[m].get(v.key, (v.label, v.method))[0],
                "method": v.method,
                "metric": cv_summary(s, ratio),
                "size_bytes": v.size_bytes,
                "parameters": v.parameters,
                "latency": lat,
                "throughput": thr,
                "peak_kb": _memory(v.predict, X, p.batch),
            }
            if v.key != "full":
                diffs = np.asarray(s) - np.asarray(full)
                d = cv_summary(diffs.tolist(), ratio)
                worse = (d["mean"] < 0) if higher else (d["mean"] > 0)
                sig = p_holm.get(v.key, 1.0) < 0.05
                row["vs_full"] = {
                    "mean_difference": d["mean"],
                    "ci_low": d["ci_low"],
                    "ci_high": d["ci_high"],
                    "p_holm": p_holm.get(v.key),
                    "outcome": ("worse" if worse else "better") if sig else "no significant difference",
                }
            row["device"] = _fits(row, p.device)
            rows.append(row)
        full_size = rows[0]["size_bytes"]
        for r in rows:
            r["size_ratio"] = round(r["size_bytes"] / full_size, 4) if full_size else None
        out_models.append(
            {
                "model": m,
                "name": names[m],
                "fit_s": round(fit_s, 4),
                "preprocessing_latency": prep_lat,
                "versions": rows,
            }
        )
    return {
        "task": task,
        "metric": metric,
        "metric_label": METRICS[metric][0],
        "higher_is_better": higher,
        "folds": p.folds,
        "repeats": p.repeats,
        "n_rows": int(len(y)),
        "n_inputs": int(prep.frame.X.shape[1]),
        "models": out_models,
        "fit_warnings": sorted(warned),
    }


def _notes(p: Any, prof: dict[str, Any] | None = None) -> list[str]:
    notes = [
        "Size is the pickled model with its preprocessing (what a Python device would load); for quantised "
        "weights, the bytes of the stored weights, scales, biases and preprocessing.",
        "Latency is one prediction of one row through the whole pipeline, as an edge device answering one "
        "sensor reading would run it; Python call overhead is included and dominates for small models.",
        "Peak memory is the Python allocations during one batch prediction (tracemalloc); the Python runtime itself "
        "(interpreter, NumPy, scikit-learn) is not included and needs tens of MB on any device.",
        "Timings are from this computer and vary between runs; compare versions within one run.",
        COMPRESSION_NOTE.strip().split("\n\n", 1)[1].replace("\n", " "),
    ]
    if prof and prof.get("fit_warnings"):
        notes.append(
            "Training stopped at the iteration limit before converging for: "
            + ", ".join(prof["fit_warnings"])
            + ". Their accuracy may improve with more iterations (model settings)."
        )
    dev = p.device
    if dev is not None:
        if dev.slowdown == 1.0:
            notes.append("Device check: latency as measured on this computer (no slowdown factor).")
        else:
            notes.append(
                f"Device check: latency multiplied by {dev.slowdown:g}, a factor {dev.slowdown_source} "
                + (
                    "on the device with the calibration workload."
                    if dev.slowdown_source == "measured"
                    else "by you, not measured."
                )
            )
    return notes


def _result(
    kind: str, title: str, p: Any, prof: dict[str, Any], origin: str, extra: dict[str, Any], digest: str, t0: float
) -> dict[str, Any]:
    return {
        "kind": kind,
        "title": title,
        "data_origin": origin,
        "params": p.model_dump(mode="json", exclude={"source", "images"}),
        "host": host_info(),
        "calibration": calibrate(),
        **prof,
        **extra,
        "device": p.device.model_dump() if p.device else None,
        "notes": _notes(p, prof),
        "provenance": {"smartagri_core": __version__, "dataset_sha256": digest, "seed": p.seed},
        "runtime_s": time.perf_counter() - t0,
    }


@register(
    kind=PluginKind.ANALYSIS,
    key="edge_profile",
    name="Edge AI profiling",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Accuracy, size, latency and memory of models and their compressed versions, measured on this computer.",
    description=(
        "Seeded repeated cross-validation for accuracy, with quantised (float32, float16, int8), pruned or thinned "
        "versions scored on the same folds as the full model; size, single-row latency, throughput and peak memory "
        "measured on this computer; a calibration workload to compare devices; an optional device-limits check."
    ),
    params=EdgeProfileParams,
    layers=["edge"],
    references=[
        "Jacob et al., Quantization and training of neural networks for efficient integer-arithmetic-only inference, "
        "CVPR (2018).",
        "Nadeau & Bengio, Inference for the generalization error, Machine Learning 52 (2003) 239-281.",
        "Banbury et al., MLPerf Tiny benchmark, NeurIPS Datasets and Benchmarks (2021).",
    ],
    phase=7,
    tags=["edge", "profiling", "quantisation", "analysis"],
)
class EdgeProfile:
    def __init__(self, params: EdgeProfileParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        progress(0.01, "Loading the dataset")
        prep = prepare(self.p)
        prof = profile_models(prep, self.p, progress, 0.03, 0.97)
        origin = getattr(self.p.source, "origin", None) if self.p.source else None
        return _result(
            "analysis.edge_profile",
            "Edge AI profiling",
            self.p,
            prof,
            str(origin or "real"),
            {"pipeline": None, "dataset_notes": prep.notes},
            prep.digest,
            t0,
        )


def _time_photos(path: Path, members: list[str], size: int, n: int, seed: int) -> dict[str, Any]:
    from smartagri_core.vision.features import FEATURE_NAMES, extract, leaf_mask, load_image

    rng = np.random.default_rng(seed)
    pick = sorted(rng.choice(len(members), size=min(n, len(members)), replace=False).tolist())
    t_load, t_mask, t_feat, kb = [], [], [], []
    with zipfile.ZipFile(path) as zf:
        data = [zf.read(members[i]) for i in pick]
    extract(load_image(data[0], size))  # warm-up
    for i, raw in enumerate(data):
        a = time.perf_counter()
        rgb = load_image(raw, size)
        b = time.perf_counter()
        leaf_mask(rgb)
        c = time.perf_counter()
        extract(rgb)
        d = time.perf_counter()
        t_load.append((b - a) * 1000)
        t_mask.append((c - b) * 1000)
        t_feat.append((d - c) * 1000)
        if i < 5:
            tracemalloc.start()
            extract(load_image(raw, size))
            kb.append(tracemalloc.get_traced_memory()[1] / 1024.0)
            tracemalloc.stop()

    def s(v: list[float]) -> dict[str, float]:
        return {"median_ms": round(float(np.median(v)), 3), "p95_ms": round(float(np.percentile(v, 95)), 3)}

    total = [x + z for x, z in zip(t_load, t_feat, strict=True)]
    return {
        "photos": len(pick),
        "image_size": size,
        "features": len(FEATURE_NAMES),
        "decode_resize": s(t_load),
        "segmentation": s(t_mask),
        "measurements": s(t_feat),
        "per_photo": s(total),
        "peak_kb": round(float(np.median(kb)), 1) if kb else None,
        "photo_bytes_median": int(np.median([len(r) for r in data])),
        "note": (
            "Per photo on this computer: decoding and resizing, then all measurements (which include the leaf "
            "segmentation, also timed on its own). The model's own prediction time is in the model table."
        ),
    }


@register(
    kind=PluginKind.ANALYSIS,
    key="edge_profile_images",
    name="Edge AI profiling of crop-health models",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Time per photo of the leaf-measurement pipeline, then accuracy, size and latency of the classifiers.",
    description=(
        "Times decoding, leaf segmentation and the 58 measurements per photo on this computer, then profiles the "
        "crop-health classifiers and their compressed versions as Edge AI profiling does."
    ),
    params=EdgeImageProfileParams,
    layers=["edge"],
    references=["Hughes & Salathé, An open access repository of images on plant health, arXiv:1511.08060 (2015)."],
    phase=7,
    tags=["edge", "profiling", "crop health", "analysis"],
)
class EdgeImageProfile:
    def __init__(self, params: EdgeImageProfileParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        prep, fs, _ = prepare_images(p, lambda f, m: progress(0.02 + 0.3 * f, m))
        progress(0.33, "Timing the measurement pipeline per photo")
        pipeline = _time_photos(fs.path, fs.index.members, p.image_size, p.photos, p.seed)
        prof = profile_models(prep, p, progress, 0.36, 0.97)
        model_med = {m["model"]: m["versions"][0]["latency"]["median_us"] / 1000.0 for m in prof["models"]}
        pipeline["end_to_end_ms"] = {m: round(pipeline["per_photo"]["median_ms"] + v, 3) for m, v in model_med.items()}
        origin = getattr(p.images, "origin", None) if p.images else None
        return _result(
            "analysis.edge_profile",
            "Edge AI profiling of crop-health models",
            p,
            prof,
            str(origin or "real"),
            {"pipeline": pipeline, "dataset_notes": prep.notes},
            fs.digest,
            t0,
        )
