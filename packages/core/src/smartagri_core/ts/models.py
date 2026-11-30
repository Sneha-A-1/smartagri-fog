"""Forecasters for the forecasting lab: the persistence baseline and models on the flattened look-back window.

Every forecaster receives standardised windows ``X`` [n, L, F] and predicts the change of the target from its last
observed value for each of the next H days, in units of the target's training standard deviation (see
:class:`smartagri_core.ts.data.Scaler`). Predicting the change makes "no change" (persistence) the natural zero,
so a model must learn something beyond persistence to score better than it.

The deep sequence models (LSTM, GRU, Transformer) are in :mod:`smartagri_core.ts.deep`.
"""

from __future__ import annotations

import pickle
import warnings
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from smartagri_core.ml.boosting import LGBM_REF, XGB_REF, BoostedRegressor
from smartagri_core.ml.models import SKLEARN
from smartagri_core.registry import EmptyParams, PluginKind, register
from smartagri_core.status import CapabilityStatus

FC = PluginKind.FORECASTER


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Forecaster:
    """Base class. ``fit`` gets training and validation windows (validation for early stopping only)."""

    stochastic = True

    def __init__(self, params: BaseModel | None = None) -> None:
        self.p = params

    def fit(self, X: np.ndarray, D: np.ndarray, Xv: np.ndarray, Dv: np.ndarray, seed: int) -> Forecaster:
        raise NotImplementedError  # pragma: no cover

    def predict(self, X: np.ndarray) -> np.ndarray:
        raise NotImplementedError  # pragma: no cover

    def size_bytes(self) -> int:
        return len(pickle.dumps(self, protocol=pickle.HIGHEST_PROTOCOL))

    def parameters(self) -> int | None:
        return None

    def info(self) -> dict[str, Any]:
        return {}


def _reg(key: str, name: str, summary: str, params: type[BaseModel] = EmptyParams, **meta: Any):
    return register(
        kind=FC,
        key=key,
        name=name,
        version="1.0.0",
        status=CapabilityStatus.IMPLEMENTED,
        summary=summary,
        params=params,
        layers=meta.pop("layers", ["fog", "cloud"]),
        phase=7,
        references=meta.pop("references", []),
        tags=["forecasting", *meta.pop("tags", [])],
        agri_applications=meta.pop("agri", ["soil moisture forecasting", "weather-driven irrigation planning"]),
        **meta,
    )


def _flat(X: np.ndarray) -> np.ndarray:
    return X.reshape(len(X), -1)


@_reg(
    "persistence",
    "Persistence (baseline)",
    "Tomorrow and every following day equal today. A forecaster must beat it.",
    tags=["baseline"],
    layers=["edge", "fog", "cloud"],
)
class Persistence(Forecaster):
    stochastic = False

    def fit(self, X, D, Xv, Dv, seed):
        self.h = D.shape[1]
        return self

    def predict(self, X):
        return np.zeros((len(X), self.h), dtype=np.float32)

    def parameters(self) -> int | None:
        return 0


class RidgeParams(_P):
    alpha: float = Field(1.0, gt=0, description="L2 penalty.")


@_reg(
    "ridge",
    "Ridge regression on the window",
    "One linear model per day ahead on every value of the look-back window.",
    RidgeParams,
    references=[SKLEARN],
    layers=["edge", "fog", "cloud"],
)
class RidgeForecaster(Forecaster):
    stochastic = False

    def fit(self, X, D, Xv, Dv, seed):
        from sklearn.linear_model import Ridge

        self.m = Ridge(alpha=self.p.alpha).fit(_flat(X), D)
        return self

    def predict(self, X):
        return self.m.predict(_flat(X))

    def parameters(self) -> int | None:
        return int(self.m.coef_.size + np.size(self.m.intercept_))


class MlpParams(_P):
    hidden: list[int] = Field(default_factory=lambda: [64, 32], min_length=1, max_length=4)
    alpha: float = Field(1e-4, ge=0, description="L2 penalty.")
    max_iter: int = Field(200, ge=10, le=2000, description="Most epochs; training stops early on the validation days.")


@_reg(
    "mlp",
    "Neural network (MLP) on the window",
    "Fully connected network on the flattened look-back window (scikit-learn, CPU).",
    MlpParams,
    references=[SKLEARN],
    tags=["deep"],
)
class MlpForecaster(Forecaster):
    def fit(self, X, D, Xv, Dv, seed):
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.neural_network import MLPRegressor

        self.m = MLPRegressor(
            hidden_layer_sizes=tuple(self.p.hidden),
            alpha=self.p.alpha,
            max_iter=self.p.max_iter,
            early_stopping=True,
            n_iter_no_change=10,
            random_state=seed,
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ConvergenceWarning)
            self.m.fit(_flat(X), D)
        return self

    def predict(self, X):
        return self.m.predict(_flat(X)).reshape(len(X), -1)

    def parameters(self) -> int | None:
        return int(sum(c.size for c in self.m.coefs_) + sum(b.size for b in self.m.intercepts_))


class BoostParams(_P):
    n_estimators: int = Field(200, ge=10, le=2000, description="Boosting rounds per day ahead.")
    learning_rate: float = Field(0.05, gt=0, le=1)
    max_depth: int = Field(6, ge=1, le=16)
    num_leaves: int = Field(31, ge=2, le=1024, description="LightGBM only.")
    subsample: float = Field(0.8, gt=0, le=1, description="Share of rows per tree (seeded).")
    colsample_bytree: float = Field(0.8, gt=0, le=1, description="Share of window values per tree (seeded).")


class _BoostedForecaster(Forecaster):
    library = "xgboost"

    def fit(self, X, D, Xv, Dv, seed):
        p = self.p
        F = _flat(X)
        self.models = [
            BoostedRegressor(
                library=self.library,
                n_estimators=p.n_estimators,
                learning_rate=p.learning_rate,
                max_depth=p.max_depth if self.library == "xgboost" else -1,
                num_leaves=p.num_leaves,
                min_child=1.0 if self.library == "xgboost" else 20,
                subsample=p.subsample,
                colsample=p.colsample_bytree,
                seed=seed + h,
            ).fit(F, D[:, h])
            for h in range(D.shape[1])
        ]
        return self

    def predict(self, X):
        F = _flat(X)
        return np.column_stack([m.predict(F) for m in self.models])


@_reg(
    "xgboost",
    "XGBoost on the window",
    "Boosted trees on every value of the look-back window, one model per day ahead.",
    BoostParams,
    references=[XGB_REF],
    tags=["boosting"],
)
class XgbForecaster(_BoostedForecaster):
    library = "xgboost"


@_reg(
    "lightgbm",
    "LightGBM on the window",
    "Leaf-wise boosted trees on every value of the look-back window, one model per day ahead.",
    BoostParams,
    references=[LGBM_REF],
    tags=["boosting"],
)
class LgbmForecaster(_BoostedForecaster):
    library = "lightgbm"
