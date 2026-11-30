"""Smaller versions of fitted models, each with its own predict and a measured deployable size.

- Linear models and MLPs: only the weights, stored as float64 (the precision scikit-learn trains in), float32,
  float16 or int8 (symmetric, one scale per output unit; biases stay float32). The float64 version shows what
  dropping training-only state (optimiser moments, loss history) saves before any change of precision.
  Prediction dequantises once, so int8 saves storage, not time (NumPy has no int8 kernels).
- Random forests: keep the first 50%, 25% or 10% of the trees.
- XGBoost and LightGBM: keep the first 50%, 25% or 10% of the boosting rounds (the cut booster is stored and
  measured on its own).
- k-nearest neighbours: keep a seeded, class-stratified 50% or 25% of the stored training points.

Other models have no compressed version here.
"""

from __future__ import annotations

import copy
import pickle
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from sklearn.base import clone
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.linear_model import LinearRegression, LogisticRegression, Ridge
from sklearn.neighbors import KNeighborsClassifier, KNeighborsRegressor
from sklearn.neural_network import MLPClassifier, MLPRegressor
from sklearn.pipeline import Pipeline

from smartagri_core.ml.boosting import _Boosted


@dataclass
class Variant:
    key: str
    label: str
    method: str
    predict: Callable[[np.ndarray], np.ndarray]
    size_bytes: int
    parameters: int | None = None


def _size(obj: object) -> int:
    return len(pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL))


def _quantise(w: np.ndarray, kind: str, axis: int) -> tuple[np.ndarray, int]:
    """Dequantised weights and the bytes needed to store them in ``kind``."""
    if kind == "float64":
        return w.astype(np.float64), w.size * 8
    if kind == "float32":
        return w.astype(np.float32).astype(np.float64), w.size * 4
    if kind == "float16":
        return w.astype(np.float16).astype(np.float64), w.size * 2
    # int8, symmetric, one scale per output unit
    amax = np.max(np.abs(w), axis=axis, keepdims=True)
    scale = np.where(amax > 0, amax / 127.0, 1.0)
    q = np.clip(np.round(w / scale), -127, 127).astype(np.int8)
    return q.astype(np.float64) * scale, w.size + scale.size * 4


_ACT = {
    "relu": lambda z: np.maximum(z, 0),
    "tanh": np.tanh,
    "logistic": lambda z: 1 / (1 + np.exp(-z)),
    "identity": lambda z: z,
}


def _linear(pipe: Pipeline, prep_bytes: int) -> list[Variant]:
    est = pipe.steps[-1][1]
    prep = pipe[:-1]
    coef = np.atleast_2d(np.asarray(est.coef_, dtype=np.float64))
    bias = np.atleast_1d(np.asarray(est.intercept_, dtype=np.float64))
    classifier = hasattr(est, "classes_")
    out = []
    for kind in ("float64", "float32", "float16", "int8"):
        w, nbytes = _quantise(coef, kind, axis=1)

        def predict(X: np.ndarray, w: np.ndarray = w) -> np.ndarray:
            z = prep.transform(X) @ w.T + bias
            if not classifier:
                return z.ravel() if z.shape[1] == 1 else z
            if z.shape[1] == 1:
                return est.classes_[(z[:, 0] > 0).astype(int)]
            return est.classes_[np.argmax(z, axis=1)]

        out.append(
            Variant(
                f"weights_{kind}",
                f"Weights {kind}",
                "quantisation",
                predict,
                prep_bytes + nbytes + bias.size * 4 + _size(getattr(est, "classes_", None)),
                int(coef.size + bias.size),
            )
        )
    return out


def _mlp(pipe: Pipeline, prep_bytes: int) -> list[Variant]:
    est = pipe.steps[-1][1]
    prep = pipe[:-1]
    act = _ACT[est.activation]
    classifier = hasattr(est, "classes_")
    n_params = int(sum(c.size for c in est.coefs_) + sum(b.size for b in est.intercepts_))
    out = []
    for kind in ("float64", "float32", "float16", "int8"):
        ws, nbytes = [], 0
        for c in est.coefs_:
            w, b = _quantise(np.asarray(c, dtype=np.float64), kind, axis=0)
            ws.append(w)
            nbytes += b
        nbytes += sum(b.size for b in est.intercepts_) * 4

        def predict(X: np.ndarray, ws: list[np.ndarray] = ws) -> np.ndarray:
            h = prep.transform(X)
            for i, (w, b) in enumerate(zip(ws, est.intercepts_, strict=True)):
                h = h @ w + b
                if i < len(ws) - 1:
                    h = act(h)
            if not classifier:
                h = np.exp(h) if est.out_activation_ == "exp" else h  # Poisson loss
                return h.ravel() if h.shape[1] == 1 else h
            if h.shape[1] == 1:
                return est.classes_[(h[:, 0] > 0).astype(int)]
            return est.classes_[np.argmax(h, axis=1)]

        out.append(
            Variant(
                f"weights_{kind}",
                f"Weights {kind}",
                "quantisation",
                predict,
                prep_bytes + nbytes + _size(getattr(est, "classes_", None)),
                n_params,
            )
        )
    return out


def _forest(pipe: Pipeline) -> list[Variant]:
    est = pipe.steps[-1][1]
    n = len(est.estimators_)
    out = []
    for share in (0.5, 0.25, 0.1):
        k = max(1, round(n * share))
        if k >= n:
            continue
        small = copy.copy(est)
        small.estimators_ = est.estimators_[:k]
        small.n_estimators = k
        p2 = Pipeline([*pipe.steps[:-1], (pipe.steps[-1][0], small)])
        out.append(Variant(f"trees_{k}", f"{k} of {n} trees", "fewer trees", p2.predict, _size(p2)))
    return out


def _boosted(pipe: Pipeline) -> list[Variant]:
    est = pipe.steps[-1][1]
    n = est.rounds_
    out = []
    for share in (0.5, 0.25, 0.1):
        k = max(1, round(n * share))
        if k >= n:
            continue
        p2 = Pipeline([*pipe.steps[:-1], (pipe.steps[-1][0], est.with_rounds(k))])
        out.append(Variant(f"rounds_{k}", f"{k} of {n} rounds", "fewer rounds", p2.predict, _size(p2)))
    return out


def _knn(pipe: Pipeline, X: np.ndarray, y: np.ndarray, seed: int) -> list[Variant]:
    est = pipe.steps[-1][1]
    Xt = pipe[:-1].transform(X)
    rng = np.random.default_rng(seed)
    out = []
    for share in (0.5, 0.25):
        if hasattr(est, "classes_"):
            keep = np.concatenate(
                [
                    rng.permutation(np.flatnonzero(y == c))[: max(est.n_neighbors, int(round(share * (y == c).sum())))]
                    for c in np.unique(y)
                ]
            )
        else:
            keep = rng.permutation(len(y))[: max(est.n_neighbors, int(round(share * len(y))))]
        small = clone(est).fit(Xt[keep], y[keep])
        p2 = Pipeline([*pipe.steps[:-1], (pipe.steps[-1][0], small)])
        out.append(
            Variant(
                f"points_{int(share * 100)}",
                f"{int(share * 100)}% of stored points",
                "fewer points",
                p2.predict,
                _size(p2),
            )
        )
    return out


def variants(pipe: Pipeline, X: np.ndarray, y: np.ndarray, seed: int) -> list[Variant]:
    """The full model first, then its compressed versions. ``X``/``y`` are the rows the pipeline was fitted on."""
    est = pipe.steps[-1][1]
    prep_bytes = _size(pipe[:-1])
    params = None
    if isinstance(est, (LogisticRegression, Ridge, LinearRegression)):
        params = int(np.size(est.coef_) + np.size(est.intercept_))
    elif isinstance(est, (MLPClassifier, MLPRegressor)):
        params = int(sum(c.size for c in est.coefs_) + sum(b.size for b in est.intercepts_))
    full = Variant("full", "Full model", "as trained", pipe.predict, _size(pipe), params)
    if isinstance(est, (LogisticRegression, Ridge, LinearRegression)):
        return [full, *_linear(pipe, prep_bytes)]
    if isinstance(est, (MLPClassifier, MLPRegressor)):
        return [full, *_mlp(pipe, prep_bytes)]
    if isinstance(est, (RandomForestClassifier, RandomForestRegressor)):
        return [full, *_forest(pipe)]
    if isinstance(est, (KNeighborsClassifier, KNeighborsRegressor)):
        return [full, *_knn(pipe, X, y, seed)]
    if isinstance(est, _Boosted):
        return [full, *_boosted(pipe)]
    return [full]


COMPRESSION_NOTE = __doc__
