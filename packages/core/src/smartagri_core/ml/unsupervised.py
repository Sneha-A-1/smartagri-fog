"""Clustering algorithms and anomaly detectors, registered as building blocks of the data processing lab.

Clustering plugins: ``cluster(X, k, seed) -> (labels, extra)``; label -1 marks noise (DBSCAN only).
Anomaly plugins: ``detect(X, seed, contamination) -> (scores, flags)``; a higher score is more anomalous and
``contamination`` is the share of rows to flag (None: the detector's own default rule).
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from sklearn.cluster import DBSCAN, AgglomerativeClustering, KMeans
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor, NearestNeighbors
from sklearn.svm import OneClassSVM

from smartagri_core.ml.models import SKLEARN
from smartagri_core.registry import EmptyParams, PluginKind, register
from smartagri_core.status import CapabilityStatus

IMPL = CapabilityStatus.IMPLEMENTED


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _reg(kind: PluginKind, key: str, name: str, summary: str, params: type[BaseModel] = EmptyParams, **meta: Any):
    return register(
        kind=kind,
        key=key,
        name=name,
        version="1.0.0",
        status=IMPL,
        summary=summary,
        params=params,
        layers=meta.pop("layers", ["fog", "cloud"]),
        phase=6,
        references=meta.pop("references", [SKLEARN]),
        tags=["ml", "unsupervised", *meta.pop("tags", [])],
        **meta,
    )


class Algorithm:
    uses_k = True
    stochastic = True

    def __init__(self, params: BaseModel | None = None) -> None:
        self.p = params


# --- clustering ----------------------------------------------------------------------------------------

CL = PluginKind.CLUSTERING


class KMeansParams(_P):
    n_init: int = Field(10, ge=1, le=100, description="Restarts from different seeded centres; the best is kept.")


@_reg(CL, "kmeans", "K-Means", "Partitions rows into k groups around centres (k-means++ start, seeded).", KMeansParams)
class KMeansAlg(Algorithm):
    def cluster(self, X: np.ndarray, k: int | None, seed: int) -> tuple[np.ndarray, dict[str, Any]]:
        km = KMeans(n_clusters=int(k or 3), n_init=self.p.n_init, random_state=seed).fit(X)
        return km.labels_, {"inertia": float(km.inertia_)}


class HierParams(_P):
    linkage: Literal["ward", "average", "complete"] = "ward"


@_reg(
    CL,
    "hierarchical",
    "Hierarchical Clustering",
    "Agglomerative clustering cut at k groups. Deterministic; memory grows with rows squared.",
    HierParams,
)
class Hierarchical(Algorithm):
    stochastic = False

    def cluster(self, X: np.ndarray, k: int | None, seed: int) -> tuple[np.ndarray, dict[str, Any]]:
        return AgglomerativeClustering(n_clusters=int(k or 3), linkage=self.p.linkage).fit_predict(X), {}


class FcmParams(_P):
    m: float = Field(2.0, gt=1.0, le=5.0, description="Fuzziness (1: hard clusters; 2 is usual).")
    max_iter: int = Field(300, ge=10, le=5000)
    tol: float = Field(1e-5, gt=0)


def fuzzy_cmeans(
    X: np.ndarray, c: int, m: float, seed: int, max_iter: int = 300, tol: float = 1e-5
) -> tuple[np.ndarray, np.ndarray, int]:
    """Bezdek's fuzzy c-means. Returns (centres, memberships n x c, iterations). Seeded random memberships."""
    rng = np.random.default_rng(seed)
    n = X.shape[0]
    u = rng.random((n, c))
    u /= u.sum(axis=1, keepdims=True)
    centres = np.zeros((c, X.shape[1]))
    it = 0
    for step in range(1, max_iter + 1):
        it = step
        um = u**m
        centres = (um.T @ X) / np.maximum(um.sum(axis=0)[:, None], 1e-12)
        d = np.linalg.norm(X[:, None, :] - centres[None, :, :], axis=2)
        d = np.fmax(d, 1e-12)
        inv = d ** (-2.0 / (m - 1.0))
        new = inv / inv.sum(axis=1, keepdims=True)
        if np.abs(new - u).max() < tol:
            u = new
            break
        u = new
    return centres, u, it


@_reg(
    CL,
    "fuzzy_cmeans",
    "Fuzzy C-Means",
    "Soft clustering: every row has a membership in each of k groups (Bezdek 1981). Hard labels by largest membership.",
    FcmParams,
    references=["Bezdek, Pattern Recognition with Fuzzy Objective Function Algorithms, Plenum, 1981."],
)
class FuzzyCMeans(Algorithm):
    def cluster(self, X: np.ndarray, k: int | None, seed: int) -> tuple[np.ndarray, dict[str, Any]]:
        p = self.p
        _, u, it = fuzzy_cmeans(X, int(k or 3), p.m, seed, p.max_iter, p.tol)
        fpc = float((u**2).sum() / X.shape[0])  # fuzzy partition coefficient: 1/c (fuzzy) .. 1 (crisp)
        return u.argmax(axis=1), {"partition_coefficient": fpc, "iterations": it}


class DbscanParams(_P):
    eps: float | None = Field(
        None, gt=0, description="Neighbourhood radius in scaled units. Empty: estimated from the k-distance curve."
    )
    min_samples: int = Field(10, ge=2, le=500, description="Rows needed within eps to start a dense region.")


def knee_eps(X: np.ndarray, min_samples: int) -> float:
    """Elbow of the sorted k-distance curve (largest distance from the chord), a common DBSCAN heuristic."""
    k = min(min_samples, X.shape[0] - 1)
    dist, _ = NearestNeighbors(n_neighbors=k + 1).fit(X).kneighbors(X)
    d = np.sort(dist[:, -1])
    x = np.linspace(0.0, 1.0, d.size)
    span = d[-1] - d[0]
    if span <= 0:
        return float(d[-1] or 0.5)
    y = (d - d[0]) / span
    return float(d[int(np.argmax(x - y))]) or float(np.median(d))


@_reg(
    CL,
    "dbscan",
    "DBSCAN",
    "Density-based clusters of any shape; sparse rows become noise. Finds the number of clusters itself.",
    DbscanParams,
    references=[SKLEARN, "Ester et al., A density-based algorithm for discovering clusters, KDD 1996."],
)
class Dbscan(Algorithm):
    uses_k = False
    stochastic = False

    def cluster(self, X: np.ndarray, k: int | None, seed: int) -> tuple[np.ndarray, dict[str, Any]]:
        eps = self.p.eps or knee_eps(X, self.p.min_samples)
        labels = DBSCAN(eps=eps, min_samples=self.p.min_samples).fit_predict(X)
        return labels, {"eps": float(eps), "eps_estimated": self.p.eps is None}


# --- anomaly detection ---------------------------------------------------------------------------------

AD = PluginKind.ANOMALY_DETECTOR
_AD_LAYERS = ["edge", "fog", "cloud"]


def _top_share(scores: np.ndarray, share: float) -> np.ndarray:
    n = scores.size
    m = max(1, int(round(share * n)))
    order = np.argsort(-scores, kind="stable")
    flags = np.zeros(n, dtype=bool)
    flags[order[:m]] = True
    return flags


class RobustZParams(_P):
    threshold: float = Field(
        3.5, gt=0, description="Robust z-score above which a value is flagged (when no share is set)."
    )


@_reg(
    AD,
    "robust_zscore",
    "Robust z-score (baseline)",
    "Flags rows with any value far from the column median, in units of the median absolute deviation.",
    RobustZParams,
    layers=_AD_LAYERS,
    references=["Iglewicz & Hoaglin, How to Detect and Handle Outliers, ASQC, 1993."],
    tags=["baseline"],
)
class RobustZ(Algorithm):
    stochastic = False

    def detect(self, X: np.ndarray, seed: int, contamination: float | None) -> tuple[np.ndarray, np.ndarray]:
        med = np.median(X, axis=0)
        mad = np.median(np.abs(X - med), axis=0)
        scale = np.where(mad > 0, mad / 0.6745, np.where(X.std(axis=0) > 0, X.std(axis=0), 1.0))
        scores = (np.abs(X - med) / scale).max(axis=1) if X.shape[1] else np.zeros(X.shape[0])
        flags = _top_share(scores, contamination) if contamination else scores > self.p.threshold
        return scores, flags


class IForestParams(_P):
    n_estimators: int = Field(200, ge=10, le=2000)


@_reg(
    AD,
    "isolation_forest",
    "Isolation Forest",
    "Rows that random splits isolate quickly are anomalous (Liu et al. 2008). Seeded.",
    IForestParams,
    layers=_AD_LAYERS,
    references=[SKLEARN, "Liu, Ting & Zhou, Isolation Forest, ICDM 2008."],
)
class IForest(Algorithm):
    def detect(self, X: np.ndarray, seed: int, contamination: float | None) -> tuple[np.ndarray, np.ndarray]:
        m = IsolationForest(
            n_estimators=self.p.n_estimators, contamination=contamination or "auto", random_state=seed, n_jobs=1
        ).fit(X)
        return -m.score_samples(X), m.predict(X) == -1


class LofParams(_P):
    n_neighbors: int = Field(20, ge=2, le=500)


@_reg(
    AD,
    "lof",
    "Local Outlier Factor",
    "Rows much less dense than their neighbours are anomalous (Breunig et al. 2000). Deterministic.",
    LofParams,
    layers=_AD_LAYERS,
    references=[SKLEARN, "Breunig et al., LOF: identifying density-based local outliers, SIGMOD 2000."],
)
class Lof(Algorithm):
    stochastic = False

    def detect(self, X: np.ndarray, seed: int, contamination: float | None) -> tuple[np.ndarray, np.ndarray]:
        m = LocalOutlierFactor(
            n_neighbors=min(self.p.n_neighbors, X.shape[0] - 1), contamination=contamination or "auto"
        )
        flags = m.fit_predict(X) == -1
        return -m.negative_outlier_factor_, flags


class OcsvmParams(_P):
    nu: float = Field(0.05, gt=0, le=0.5, description="Used when no share to flag is set.")
    max_fit_rows: int = Field(5000, ge=100, le=50000, description="Fit on at most this many seeded rows (it is slow).")


@_reg(
    AD,
    "one_class_svm",
    "One-Class SVM",
    "Learns a boundary around normal rows with an RBF kernel (Schölkopf et al. 2001).",
    OcsvmParams,
    layers=_AD_LAYERS,
    references=[
        SKLEARN,
        "Schölkopf et al., Estimating the support of a high-dimensional distribution, Neural Comput. 2001.",
    ],
)
class Ocsvm(Algorithm):
    stochastic = False  # randomness only from the seeded fitting subsample

    def detect(self, X: np.ndarray, seed: int, contamination: float | None) -> tuple[np.ndarray, np.ndarray]:
        n = X.shape[0]
        fit_rows = X
        if n > self.p.max_fit_rows:
            fit_rows = X[np.sort(np.random.default_rng(seed).choice(n, self.p.max_fit_rows, replace=False))]
        m = OneClassSVM(nu=contamination or self.p.nu, gamma="scale").fit(fit_rows)
        scores = -m.decision_function(X)
        return scores, (_top_share(scores, contamination) if contamination else m.predict(X) == -1)


class AutoencoderParams(_P):
    hidden: list[int] = Field(
        default_factory=list,
        max_length=5,
        description=(
            "Neurons per layer; the smallest is the bottleneck and should be narrower than the number of columns. "
            "Empty: 2×columns, columns÷2, 2×columns (at least 8, 2, 8)."
        ),
    )
    activation: Literal["tanh", "relu"] = Field(
        "tanh", description="tanh was the more stable over seeds on the sample data; relu can leave dead units."
    )
    alpha: float = Field(1e-4, ge=0, description="L2 penalty.")
    max_iter: int = Field(400, ge=50, le=5000, description="Training epochs (Adam, early stopping off).")
    max_fit_rows: int = Field(20000, ge=100, le=200000, description="Train on at most this many seeded rows.")
    threshold: float = Field(
        3.5,
        gt=0,
        description="Robust z-score of the log reconstruction error above which a row is flagged (no share set).",
    )


@_reg(
    AD,
    "autoencoder",
    "Autoencoder",
    "A small neural network learns to compress and rebuild the rows; rows it rebuilds badly are anomalous. Seeded.",
    AutoencoderParams,
    layers=_AD_LAYERS,
    description=(
        "A dense autoencoder (scikit-learn multilayer perceptron trained to reproduce its standardised input through "
        "a narrow bottleneck, Adam, CPU). The anomaly score is each row's mean squared reconstruction error. It learns "
        "from all rows, so it assumes anomalies are rare."
    ),
    references=[
        SKLEARN,
        "Hinton & Salakhutdinov, Reducing the dimensionality of data with neural networks, Science 313 (2006) 504-507.",
        "Sakurada & Yairi, Anomaly detection using autoencoders with nonlinear dimensionality reduction, MLSDA 2014.",
    ],
    tags=["deep"],
)
class Autoencoder(Algorithm):
    def detect(self, X: np.ndarray, seed: int, contamination: float | None) -> tuple[np.ndarray, np.ndarray]:
        import warnings

        from sklearn.exceptions import ConvergenceWarning
        from sklearn.neural_network import MLPRegressor

        n = X.shape[0]
        mu = X.mean(axis=0)
        sd = np.where(X.std(axis=0) > 0, X.std(axis=0), 1.0)
        Z = (X - mu) / sd
        fit_rows = Z
        if n > self.p.max_fit_rows:
            fit_rows = Z[np.sort(np.random.default_rng(seed).choice(n, self.p.max_fit_rows, replace=False))]
        d = X.shape[1]
        wide, narrow = max(8, 2 * d), max(2, d // 2)
        net = MLPRegressor(
            hidden_layer_sizes=tuple(self.p.hidden or [wide, narrow, wide]),
            activation=self.p.activation,
            alpha=self.p.alpha,
            max_iter=self.p.max_iter,
            random_state=seed,
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ConvergenceWarning)
            net.fit(fit_rows, fit_rows)
        scores = ((net.predict(Z).reshape(Z.shape) - Z) ** 2).mean(axis=1)
        if contamination:
            return scores, _top_share(scores, contamination)
        # errors are skewed (squares), so the robust z-score is taken on their logarithm
        logs = np.log(scores + 1e-12)
        med = np.median(logs)
        mad = np.median(np.abs(logs - med)) / 0.6745
        return scores, (logs - med) / (mad if mad > 0 else 1.0) > self.p.threshold
