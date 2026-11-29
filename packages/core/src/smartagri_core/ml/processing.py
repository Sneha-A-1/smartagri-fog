"""Data processing lab: data quality and dimensionality reduction, clustering, and anomaly detection.

Every comparison follows the same rule as the rest of the platform: identical inputs for every algorithm and
statistics over repeated runs. For clustering and anomaly detection, each run uses one seeded random subsample of
the rows (by default 80%), the *same* subsamples for every algorithm, and the run's seed for any randomness inside
the algorithm. Deterministic algorithms therefore still vary from run to run with the data, which measures how
stable their result is. Algorithms are compared with the Friedman test and Holm-corrected Wilcoxon tests paired
by subsample (:func:`smartagri_core.stats.compare`).
"""

from __future__ import annotations

import math
import time
import warnings
from collections import Counter
from itertools import combinations
from typing import Any

import numpy as np
import sklearn
from pydantic import Field, model_validator
from sklearn.decomposition import PCA
from sklearn.metrics import (
    adjusted_rand_score,
    average_precision_score,
    calinski_harabasz_score,
    davies_bouldin_score,
    f1_score,
    normalized_mutual_info_score,
    precision_score,
    recall_score,
    roc_auc_score,
    silhouette_score,
)

from smartagri_core import __version__
from smartagri_core.data.tables import Table
from smartagri_core.ml.data import (
    Frame,
    TabularParams,
    build_frame,
    column_values,
    dataset_info,
    finite,
    label_text,
    load_source,
    preprocessor,
    subsample,
)
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, PluginNotFoundError, get_registry, register
from smartagri_core.stats import compare, summarize
from smartagri_core.status import CapabilityStatus

MAX_POINTS = 3000
MAX_CORR = 30
TRUE_WORDS = {"1", "true", "yes", "y", "anomaly", "anomalous", "fault", "faulty", "outlier", "abnormal", "bad"}
FALSE_WORDS = {"0", "false", "no", "n", "normal", "ok", "good", "clean"}


def _check_keys(kind: str, keys: list[str]) -> None:
    reg = get_registry()
    reg.ensure_loaded()
    if len(set(keys)) != len(keys):
        raise ValueError("Each algorithm may appear only once")
    for k in keys:
        try:
            ok = reg.get(f"{kind}:{k}").runnable
        except (KeyError, PluginNotFoundError):
            ok = False
        if not ok:
            raise ValueError(f"Unknown or unavailable {kind.replace('_', ' ')}: {k}")


def _load(
    p: TabularParams, exclude: tuple[str, ...] = (), numeric_only: bool = False
) -> tuple[Table, str, Frame, np.ndarray, list[str]]:
    table, digest = load_source(p.source)
    for col in exclude:
        if col and col not in table.columns:
            raise ValueError(f"Unknown column: {col}")
    frame = build_frame(table, [f for f in p.features if f not in exclude], exclude=exclude, numeric_only=numeric_only)
    prep = preprocessor(frame, p.impute, p.scaling).fit(frame.X)
    return table, digest, frame, prep.transform(frame.X), [str(n) for n in prep.get_feature_names_out()]


def _base(p: TabularParams, table: Table, digest: str, kind: str, title: str, frame: Frame) -> dict[str, Any]:
    return {
        "kind": kind,
        "title": title,
        "data_origin": p.source.origin if p.source else "real",
        "dataset": dataset_info(p.source, digest, table),  # type: ignore[arg-type]
        "params": p.model_dump(mode="json", exclude={"source"}),
        "data": frame.describe(),
    }


def _provenance(digest: str) -> dict[str, Any]:
    return {
        "smartagri_core": __version__,
        "scikit_learn": sklearn.__version__,
        "numpy": np.__version__,
        "dataset_sha256": digest,
    }


def _projection(X: np.ndarray, idx: np.ndarray, seed: int) -> tuple[list[list[float]], list[float]]:
    """2-D principal-component coordinates of the rows ``idx`` (PCA fitted on all rows)."""
    if X.shape[1] == 0:
        return [[0.0, 0.0] for _ in idx], [0.0, 0.0]
    k = min(2, X.shape[1], X.shape[0])
    pca = PCA(n_components=k, random_state=seed).fit(X)
    xy = pca.transform(X[idx])
    if k == 1:
        xy = np.hstack([xy, np.zeros((xy.shape[0], 1))])
    ratio = [float(v) for v in pca.explained_variance_ratio_] + [0.0] * (2 - k)
    return [[round(float(a), 5), round(float(b), 5)] for a, b in xy], ratio


def _subsets(n: int, runs: int, share: float, seed: int) -> list[np.ndarray]:
    rng = np.random.default_rng([seed, 0xC1])
    m = max(3, int(round(share * n)))
    return [np.sort(rng.choice(n, size=min(m, n), replace=False)) for _ in range(runs)]


def _pair_overlap(a_rows: np.ndarray, b_rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    _, ia, ib = np.intersect1d(a_rows, b_rows, assume_unique=True, return_indices=True)
    return ia, ib


# --- data quality and dimensionality reduction ---------------------------------------------------------


class ReductionParams(TabularParams):
    color_by: str | None = Field(None, description="Column used to colour the points (for example crop or field).")
    max_points: int = Field(
        MAX_POINTS, ge=100, le=20000, description="Points drawn in the projection (seeded subsample)."
    )


def _quality(frame: Frame) -> list[dict[str, Any]]:
    out = []
    for j, name in enumerate(frame.columns):
        col = frame.X[:, j]
        if j in frame.numeric:
            v = col.astype(float)
            ok = v[~np.isnan(v)]
            out.append(
                {
                    "name": name,
                    "type": "number",
                    "missing": int(np.isnan(v).sum()),
                    "mean": finite(ok.mean()) if ok.size else None,
                    "std": finite(ok.std(ddof=1)) if ok.size > 1 else None,
                    "min": finite(ok.min()) if ok.size else None,
                    "max": finite(ok.max()) if ok.size else None,
                }
            )
        else:
            vals = [v for v in col if v is not None]
            top = Counter(vals).most_common(1)
            out.append(
                {
                    "name": name,
                    "type": "category",
                    "missing": len(col) - len(vals),
                    "distinct": len(set(vals)),
                    "top": top[0][0] if top else None,
                }
            )
    return out


def _correlation(frame: Frame) -> dict[str, Any] | None:
    idx = frame.numeric[:MAX_CORR]
    if len(idx) < 2:
        return None
    M = frame.X[:, idx].astype(float)
    k = len(idx)
    r = np.full((k, k), np.nan)
    for a in range(k):
        r[a, a] = 1.0
        for b in range(a + 1, k):
            ok = ~(np.isnan(M[:, a]) | np.isnan(M[:, b]))
            if ok.sum() > 2 and M[ok, a].std() > 0 and M[ok, b].std() > 0:
                r[a, b] = r[b, a] = float(np.corrcoef(M[ok, a], M[ok, b])[0, 1])
    return {"columns": [frame.columns[i] for i in idx], "r": [[finite(v) for v in row] for row in r]}


@register(
    kind=PluginKind.ANALYSIS,
    key="dimensionality_reduction",
    name="Data quality and PCA",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Column quality, correlations and principal component analysis of a registered dataset, with a 2-D map.",
    description=(
        "Missing values and ranges per column, Pearson correlations of number columns, explained variance per "
        "principal component, the components needed for 80/90/95% of the variance, the inputs that load most on "
        "each component, and a 2-D projection of the rows."
    ),
    params=ReductionParams,
    layers=["fog", "cloud"],
    phase=6,
    references=["Jolliffe & Cadima, Principal component analysis: a review, Phil. Trans. R. Soc. A 374 (2016)."],
    tags=["ml", "analysis", "preprocessing"],
)
class DimensionalityReduction:
    def __init__(self, params: ReductionParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        progress(0.05, "Reading the dataset")
        table, digest, frame, Xp, names = _load(p, exclude=(p.color_by,) if p.color_by and not p.features else ())
        if Xp.shape[0] < 3:
            raise ValueError("At least three rows are needed")
        progress(0.4, "Principal components")
        k = min(Xp.shape)
        pca = PCA(n_components=k, svd_solver="full", random_state=p.seed).fit(Xp)
        ratio = [float(v) for v in pca.explained_variance_ratio_]
        cum = np.cumsum(ratio)
        needed = {str(t): int(np.searchsorted(cum, t / 100.0 - 1e-12) + 1) for t in (80, 90, 95)}
        loadings = []
        for c in range(min(3, k)):
            comp = pca.components_[c]
            order = np.argsort(-np.abs(comp))[:10]
            loadings.append(
                {
                    "component": c + 1,
                    "explained": ratio[c],
                    "top": [{"input": names[i], "loading": float(comp[i])} for i in order],
                }
            )
        idx = subsample(frame.n, p.max_points, p.seed)
        xy, _ = _projection(Xp, idx, p.seed)
        color = None
        if p.color_by:
            vals = column_values(table, p.color_by)
            color = {
                "column": p.color_by,
                "values": [None if vals[frame.keep[i]] is None else label_text(vals[frame.keep[i]]) for i in idx],
            }
        notes = list(frame.notes)
        if p.scaling == "none":
            notes.append("Without scaling, columns with large units dominate the principal components.")
        result = _base(p, table, digest, "processing.reduction", "Data quality and PCA", frame)
        result |= {
            "quality": _quality(frame),
            "correlation": _correlation(frame),
            "inputs": names,
            "explained": ratio[:30],
            "cumulative": [float(v) for v in cum[:30]],
            "components_needed": needed,
            "loadings": loadings,
            "points": {"xy": xy, "rows": [int(frame.keep[i]) + 1 for i in idx], "color": color},
            "notes": notes,
            "summary": {
                "rows": frame.n,
                "inputs": len(names),
                "pc1_share": finite(ratio[0]),
                "components_for_90pct": needed["90"],
            },
            "provenance": _provenance(digest),
            "runtime_s": time.perf_counter() - t0,
        }
        progress(1.0, "Done")
        return result


# --- clustering ------------------------------------------------------------------------------------------

CLUSTER_METRICS = {
    "silhouette": ("Silhouette", True),
    "davies_bouldin": ("Davies-Bouldin", False),
    "calinski_harabasz": ("Calinski-Harabasz", True),
    "clusters": ("Clusters found", True),
    "noise_share": ("Noise share", False),
    "ari": ("Adjusted Rand vs known groups", True),
    "nmi": ("NMI vs known groups", True),
}


class ClusteringParams(TabularParams):
    algorithms: list[str] = Field(
        default_factory=lambda: ["kmeans", "hierarchical", "fuzzy_cmeans", "dbscan"], min_length=1, max_length=8
    )
    algorithm_params: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Parameters per algorithm key."
    )
    k_values: list[int] = Field(
        default_factory=lambda: [2, 3, 4, 5, 6], min_length=1, max_length=12, description="Numbers of clusters to try."
    )
    runs: int = Field(10, ge=2, le=50, description="Seeded subsamples per setting (the same ones for every algorithm).")
    subsample: float = Field(0.8, ge=0.5, le=0.95, description="Share of the rows in each subsample.")
    compare_with: str | None = Field(
        None, description="Column with known groups (for example soil type) to measure agreement with (ARI, NMI)."
    )
    max_rows: int = Field(5000, ge=100, le=20000, description="Larger datasets are reduced to this many seeded rows.")

    @model_validator(mode="after")
    def _check(self) -> ClusteringParams:
        _check_keys("clustering", self.algorithms)
        if any(k < 2 or k > 30 for k in self.k_values):
            raise ValueError("Numbers of clusters must be between 2 and 30")
        return self


def _cluster_scores(X: np.ndarray, labels: np.ndarray, truth: np.ndarray | None, seed: int) -> dict[str, float]:
    core = labels >= 0
    found = len(set(labels[core].tolist()))
    out = {k: math.nan for k in CLUSTER_METRICS}
    out["clusters"] = float(found)
    out["noise_share"] = float(1.0 - core.mean())
    if found >= 2 and core.sum() > found:
        Xc, lc = X[core], labels[core]
        out["silhouette"] = float(silhouette_score(Xc, lc, sample_size=min(4000, Xc.shape[0]), random_state=seed))
        out["davies_bouldin"] = float(davies_bouldin_score(Xc, lc))
        out["calinski_harabasz"] = float(calinski_harabasz_score(Xc, lc))
    if truth is not None:
        ok = truth != ""
        if ok.sum() >= 2:
            out["ari"] = float(adjusted_rand_score(truth[ok], labels[ok]))
            out["nmi"] = float(normalized_mutual_info_score(truth[ok], labels[ok]))
    return out


def _profiles(frame: Frame, rows: np.ndarray, labels: np.ndarray) -> list[dict[str, Any]]:
    out = []
    num = frame.numeric_matrix()[rows]
    for c in sorted(set(labels.tolist())):
        sel = labels == c
        prof: dict[str, Any] = {"cluster": int(c), "size": int(sel.sum()), "means": {}, "top": {}}
        for j, i in enumerate(frame.numeric):
            v = num[sel, j]
            v = v[~np.isnan(v)]
            prof["means"][frame.columns[i]] = finite(v.mean()) if v.size else None
        for i in frame.categorical:
            vals = [x for x in frame.X[rows[sel], i] if x is not None]
            top = Counter(vals).most_common(1)
            prof["top"][frame.columns[i]] = top[0][0] if top else None
        out.append(prof)
    return out


@register(
    kind=PluginKind.ANALYSIS,
    key="clustering",
    name="Clustering comparison",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Compares clustering algorithms and numbers of clusters on a registered dataset over seeded subsamples.",
    description=(
        "For each algorithm and k: silhouette, Davies-Bouldin and Calinski-Harabasz scores, cluster count and noise "
        "share as mean and 95% CI over the same seeded subsamples, stability (adjusted Rand index between runs), "
        "optional agreement with known groups, Friedman/Wilcoxon tests between the algorithms' best settings, and "
        "cluster profiles (for example as candidate management zones)."
    ),
    params=ClusteringParams,
    layers=["fog", "cloud"],
    phase=6,
    references=[
        "Rousseeuw, Silhouettes, J. Comput. Appl. Math. 20 (1987) 53-65.",
        "Hennig, Cluster-wise assessment of cluster stability, Comput. Stat. Data Anal. 52 (2007) 258-271.",
    ],
    tags=["ml", "analysis", "unsupervised"],
)
class ClusteringComparison:
    def __init__(self, params: ClusteringParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        reg = get_registry()
        progress(0.01, "Reading the dataset")
        table, digest, frame, Xp, _ = _load(p, exclude=(p.compare_with,) if p.compare_with else ())
        notes = list(frame.notes)
        base = subsample(frame.n, p.max_rows, p.seed)
        if base.size < frame.n:
            notes.append(f"The dataset has {frame.n} usable rows; a seeded sample of {base.size} was clustered.")
        X = Xp[base]
        if X.shape[0] < 10:
            raise ValueError("At least 10 rows are needed for clustering")
        truth = None
        if p.compare_with:
            vals = column_values(table, p.compare_with)
            truth = np.array(
                ["" if vals[frame.keep[i]] is None else label_text(vals[frame.keep[i]]) for i in base], dtype=object
            )
        subsets = _subsets(X.shape[0], p.runs, p.subsample, p.seed)
        algs = {a: reg.create(f"clustering:{a}", p.algorithm_params.get(a) or {}) for a in p.algorithms}
        names = {a: reg.get(f"clustering:{a}").name for a in p.algorithms}
        plan = [(a, k) for a in p.algorithms for k in (p.k_values if algs[a].uses_k else [None])]
        total = len(plan) * (p.runs + 1)
        done = 0
        settings: list[dict[str, Any]] = []
        for a, k in plan:
            values: dict[str, list[float]] = {m: [] for m in CLUSTER_METRICS}
            labels_runs: list[np.ndarray] = []
            extras: list[dict[str, Any]] = []
            for r, S in enumerate(subsets):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    labels, extra = algs[a].cluster(X[S], k, p.seed + r)
                labels_runs.append(np.asarray(labels))
                extras.append(extra)
                s = _cluster_scores(X[S], np.asarray(labels), truth[S] if truth is not None else None, p.seed + r)
                for m in CLUSTER_METRICS:
                    values[m].append(s[m])
                done += 1
                progress(0.02 + 0.9 * done / total, f"{names[a]}{f', k = {k}' if k else ''}: run {r + 1}")
            stability = []
            for i, j in combinations(range(len(subsets)), 2):
                ia, ib = _pair_overlap(subsets[i], subsets[j])
                stability.append(float(adjusted_rand_score(labels_runs[i][ia], labels_runs[j][ib])))
            extra_mean = {
                key: float(np.mean([e[key] for e in extras]))
                for key in extras[0]
                if isinstance(extras[0][key], int | float) and not isinstance(extras[0][key], bool)
            }
            settings.append(
                {
                    "algorithm": a,
                    "k": k,
                    "label": names[a] + (f" (k={k})" if k else ""),
                    "summary": {
                        m: summarize(v) for m, v in values.items() if truth is not None or m not in ("ari", "nmi")
                    },
                    "values": {m: v for m, v in values.items() if truth is not None or m not in ("ari", "nmi")},
                    "stability": summarize(stability),
                    "extra": extra_mean,
                }
            )

        def sil(s: dict[str, Any]) -> float:
            v = s["summary"]["silhouette"]["mean"]
            return -math.inf if math.isnan(v) else v

        best = {a: max((s for s in settings if s["algorithm"] == a), key=sil) for a in p.algorithms}
        overall = max(best.values(), key=sil)
        tests = None
        defined = {a: s for a, s in best.items() if all(not math.isnan(v) for v in s["values"]["silhouette"])}
        skipped = [names[a] for a in best if a not in defined]
        if skipped:
            notes.append(
                f"Left out of the tests: {', '.join(skipped)} (fewer than two clusters in some runs, so the "
                "scores are undefined)."
            )
        if len(defined) >= 2:
            tests = {
                "silhouette": compare({a: defined[a]["values"]["silhouette"] for a in defined}, True),
                "davies_bouldin": compare({a: defined[a]["values"]["davies_bouldin"] for a in defined}, False),
            }
        # Final labels: each algorithm's best setting fitted on all clustered rows with the base seed.
        idx = subsample(X.shape[0], MAX_POINTS, p.seed)
        xy, ratio = _projection(X, idx, p.seed)
        final: dict[str, Any] = {}
        for a, s in best.items():
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                labels, _ = algs[a].cluster(X, s["k"], p.seed)
            labels = np.asarray(labels)
            final[a] = {
                "k": s["k"],
                "labels": [int(v) for v in labels[idx]],
                "profiles": _profiles(frame, base, labels),
            }
            done += 1
            progress(0.02 + 0.9 * done / total, f"{names[a]}: all rows")
        if any(not algs[a].uses_k for a in p.algorithms):
            notes.append("DBSCAN chooses the number of clusters itself; its rows labelled -1 are noise.")
        notes.append(
            "Silhouette and Davies-Bouldin favour compact, round clusters; they cannot tell whether the groups are "
            "agronomically meaningful. Check the cluster profiles against field knowledge."
        )
        result = _base(p, table, digest, "processing.clustering", "Clustering comparison", frame)
        result |= {
            "names": names,
            "metrics": {m: {"label": lab, "higher_is_better": hib} for m, (lab, hib) in CLUSTER_METRICS.items()},
            "runs": p.runs,
            "subsample": p.subsample,
            "rows_clustered": int(X.shape[0]),
            "settings": settings,
            "best": {a: {"k": s["k"], "label": s["label"]} for a, s in best.items()},
            "overall": overall["algorithm"],
            "tests": tests,
            "points": {"xy": xy, "explained": ratio, "rows": [int(frame.keep[base[i]]) + 1 for i in idx]},
            "final": final,
            "notes": notes,
            "summary": {
                "rows": int(X.shape[0]),
                "best": overall["label"],
                "silhouette": finite(overall["summary"]["silhouette"]["mean"]),
            },
            "provenance": _provenance(digest),
            "runtime_s": time.perf_counter() - t0,
        }
        progress(1.0, "Done")
        return result


# --- anomaly detection ---------------------------------------------------------------------------------

ANOMALY_METRICS = {
    "roc_auc": ("ROC AUC", True),
    "pr_auc": ("PR AUC (average precision)", True),
    "f1": ("F1 of flagged rows", True),
    "precision": ("Precision", True),
    "recall": ("Recall", True),
    "flagged_share": ("Share flagged", True),
    "stability": ("Stability (Jaccard between runs)", True),
}


class AnomalyParams(TabularParams):
    detectors: list[str] = Field(
        default_factory=lambda: ["robust_zscore", "isolation_forest", "lof", "one_class_svm"],
        min_length=1,
        max_length=8,
    )
    detector_params: dict[str, dict[str, Any]] = Field(default_factory=dict, description="Parameters per detector key.")
    contamination: float | None = Field(
        0.05,
        gt=0,
        le=0.5,
        description=(
            "Share of rows each detector flags (the same for all, so they are comparable). "
            "Empty: each detector's own rule."
        ),
    )
    label_column: str | None = Field(
        None, description="Column marking known anomalies (1/true/yes/fault...) to score the detectors against."
    )
    runs: int = Field(10, ge=2, le=50, description="Seeded subsamples (the same ones for every detector).")
    subsample: float = Field(0.8, ge=0.5, le=0.95)
    top: int = Field(25, ge=5, le=200, description="Most anomalous rows to list.")

    @model_validator(mode="after")
    def _check(self) -> AnomalyParams:
        _check_keys("anomaly_detector", self.detectors)
        return self


def parse_truth(values: list[Any]) -> np.ndarray:
    """Known-anomaly labels as 1 / 0, or -1 where missing. Unrecognised values are an error."""
    out = np.full(len(values), -1, dtype=int)
    unknown: set[str] = set()
    for i, v in enumerate(values):
        if v is None:
            continue
        s = label_text(v).lower()
        if s in TRUE_WORDS:
            out[i] = 1
        elif s in FALSE_WORDS:
            out[i] = 0
        else:
            unknown.add(str(v))
    if unknown:
        raise ValueError(
            "The label column must mark anomalies as 1/true/yes/anomaly/fault and normal rows as 0/false/no/normal; "
            f"found: {', '.join(sorted(unknown)[:5])}"
        )
    return out


def _truth_scores(truth: np.ndarray, scores: np.ndarray, flags: np.ndarray) -> dict[str, float]:
    ok = truth >= 0
    t, s, f = truth[ok], scores[ok], flags[ok]
    out = {k: math.nan for k in ("roc_auc", "pr_auc", "f1", "precision", "recall")}
    if t.size and 0 < t.sum() < t.size:
        out["roc_auc"] = float(roc_auc_score(t, s))
        out["pr_auc"] = float(average_precision_score(t, s))
        out["f1"] = float(f1_score(t, f, zero_division=0))
        out["precision"] = float(precision_score(t, f, zero_division=0))
        out["recall"] = float(recall_score(t, f, zero_division=0))
    return out


def _jaccard(a: np.ndarray, b: np.ndarray) -> float:
    union = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / union) if union else 1.0


@register(
    kind=PluginKind.ANALYSIS,
    key="anomaly_detection",
    name="Anomaly detection comparison",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Compares anomaly detectors on the number columns of a registered dataset over seeded subsamples.",
    description=(
        "Flags the same share of rows with every detector, measures how much they agree, how stable each is across "
        "seeded subsamples, and (when a column marks known anomalies) ROC AUC, PR AUC, precision, recall and F1 with "
        "95% CIs and Friedman/Wilcoxon tests. Lists the most anomalous rows."
    ),
    params=AnomalyParams,
    layers=["edge", "fog", "cloud"],
    phase=6,
    references=["Chandola, Banerjee & Kumar, Anomaly detection: a survey, ACM Comput. Surv. 41 (2009)."],
    tags=["ml", "analysis", "unsupervised"],
)
class AnomalyComparison:
    def __init__(self, params: AnomalyParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        reg = get_registry()
        progress(0.01, "Reading the dataset")
        exclude = (p.label_column,) if p.label_column else ()
        table, digest, frame, X, _ = _load(p, exclude=exclude, numeric_only=True)
        if X.shape[0] < 20:
            raise ValueError("At least 20 rows are needed for anomaly detection")
        notes = list(frame.notes)
        truth = None
        if p.label_column:
            vals = column_values(table, p.label_column)
            truth = parse_truth([vals[i] for i in frame.keep])
            pos = int((truth == 1).sum())
            if pos == 0 or pos == int((truth >= 0).sum()):
                raise ValueError("The label column must contain both anomalous and normal rows")
        dets = {d: reg.create(f"anomaly_detector:{d}", p.detector_params.get(d) or {}) for d in p.detectors}
        names = {d: reg.get(f"anomaly_detector:{d}").name for d in p.detectors}
        subsets = _subsets(X.shape[0], p.runs, p.subsample, p.seed)
        total = len(p.detectors) * (p.runs + 1)
        done = 0
        full_scores: dict[str, np.ndarray] = {}
        full_flags: dict[str, np.ndarray] = {}
        values: dict[str, dict[str, list[float]]] = {}
        for d in p.detectors:
            values[d] = {m: [] for m in ANOMALY_METRICS}
            flags_runs = []
            for r, S in enumerate(subsets):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    s, f = dets[d].detect(X[S], p.seed + r, p.contamination)
                flags_runs.append(np.asarray(f, dtype=bool))
                values[d]["flagged_share"].append(float(np.mean(f)))
                if truth is not None:
                    for m, v in _truth_scores(truth[S], np.asarray(s), np.asarray(f, dtype=bool)).items():
                        values[d][m].append(v)
                done += 1
                progress(0.02 + 0.9 * done / total, f"{names[d]}: run {r + 1}")
            for i, j in combinations(range(len(subsets)), 2):
                ia, ib = _pair_overlap(subsets[i], subsets[j])
                values[d]["stability"].append(_jaccard(flags_runs[i][ia], flags_runs[j][ib]))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                s, f = dets[d].detect(X, p.seed, p.contamination)
            full_scores[d], full_flags[d] = np.asarray(s, dtype=float), np.asarray(f, dtype=bool)
            done += 1
            progress(0.02 + 0.9 * done / total, f"{names[d]}: all rows")
        metrics = [m for m in ANOMALY_METRICS if truth is not None or m in ("flagged_share", "stability")]
        table_out = {d: {m: summarize(values[d][m]) for m in metrics} for d in p.detectors}
        tests = None
        if len(p.detectors) >= 2:
            keys = ["roc_auc", "f1", "stability"] if truth is not None else ["stability"]
            tests = {m: compare({d: values[d][m] for d in p.detectors}, True) for m in keys}
        agreement = [[_jaccard(full_flags[a], full_flags[b]) for b in p.detectors] for a in p.detectors]
        n = X.shape[0]
        ranks = np.mean(
            [np.argsort(np.argsort(full_scores[d], kind="stable"), kind="stable") / max(n - 1, 1) for d in p.detectors],
            axis=0,
        )
        votes = np.sum([full_flags[d] for d in p.detectors], axis=0)
        order = np.argsort(-ranks, kind="stable")[: p.top]
        cols = frame.columns
        top_rows = []
        for i in order:
            raw = table.rows[frame.keep[i]]
            top_rows.append(
                {
                    "row": int(frame.keep[i]) + 1,
                    "score": float(ranks[i]),
                    "flagged_by": [d for d in p.detectors if full_flags[d][i]],
                    "values": {c: raw[table.columns.index(c)] for c in cols},
                    "label": None if truth is None or truth[i] < 0 else int(truth[i]),
                }
            )
        full_truth = None
        if truth is not None:
            full_truth = {d: _truth_scores(truth, full_scores[d], full_flags[d]) for d in p.detectors}
        idx = subsample(n, MAX_POINTS, p.seed)
        xy, ratio = _projection(X, idx, p.seed)
        if truth is None:
            notes.append(
                "No label column was given, so there is no ground truth: detectors are compared only by agreement and "
                "stability. A detector that flags many rows others ignore is not necessarily wrong."
            )
        if p.contamination is None:
            notes.append("Each detector used its own flagging rule, so the numbers of flagged rows differ.")
        result = _base(p, table, digest, "processing.anomaly", "Anomaly detection comparison", frame)
        result |= {
            "names": names,
            "metrics": {
                m: {"label": ANOMALY_METRICS[m][0], "higher_is_better": ANOMALY_METRICS[m][1]} for m in metrics
            },
            "runs": p.runs,
            "subsample": p.subsample,
            "labelled": truth is not None,
            "known_anomalies": None if truth is None else int((truth == 1).sum()),
            "table": table_out,
            "values": values,
            "tests": tests,
            "full": {
                d: {"flagged": int(full_flags[d].sum()), **(full_truth[d] if full_truth else {})} for d in p.detectors
            },
            "agreement": agreement,
            "consensus": {str(k): int(v) for k, v in sorted(Counter(votes.tolist()).items())},
            "top": top_rows,
            "points": {
                "xy": xy,
                "explained": ratio,
                "rows": [int(frame.keep[i]) + 1 for i in idx],
                "votes": [int(votes[i]) for i in idx],
                "label": None if truth is None else [int(truth[i]) for i in idx],
            },
            "notes": notes,
            "summary": {
                "rows": n,
                "detectors": len(p.detectors),
                "flagged_by_all": int((votes == len(p.detectors)).sum()),
                **(
                    {
                        "best_roc_auc": names[
                            max(p.detectors, key=lambda d: np.nan_to_num(table_out[d]["roc_auc"]["mean"], nan=-1))
                        ]
                    }
                    if truth is not None
                    else {}
                ),
            },
            "provenance": _provenance(digest),
            "runtime_s": time.perf_counter() - t0,
        }
        progress(1.0, "Done")
        return result
