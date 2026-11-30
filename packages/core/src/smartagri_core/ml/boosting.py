"""XGBoost and LightGBM, registered as classifiers and regressors of the ML lab.

Both are trained through their native APIs (not their scikit-learn wrappers) so that:

- class labels can be any text (they are encoded to 0..k-1 here and decoded on prediction);
- training is single-threaded and seeded, so the same seed and data give the same model (LightGBM also runs in
  its ``deterministic`` mode);
- a fitted model can be cut to its first *k* boosting rounds (:meth:`_Boosted.with_rounds`), which the edge
  profiler uses as the "fewer rounds" smaller version. The cut model is a real, smaller booster, so its stored
  size is measured, not estimated.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

import numpy as np
from pydantic import Field
from sklearn.base import BaseEstimator, ClassifierMixin, RegressorMixin
from sklearn.preprocessing import LabelEncoder

from smartagri_core.ml.models import _P, Model, _reg
from smartagri_core.registry import PluginKind

XGB_REF = "Chen & Guestrin, XGBoost: A Scalable Tree Boosting System, KDD 2016."
LGBM_REF = "Ke et al., LightGBM: A Highly Efficient Gradient Boosting Decision Tree, NeurIPS 2017."

Library = Literal["xgboost", "lightgbm"]


class _Boosted(BaseEstimator):
    """Shared fitting and prediction for both libraries. ``booster_`` is the native model."""

    _classifier = False

    def __init__(
        self,
        library: Library = "xgboost",
        n_estimators: int = 200,
        learning_rate: float = 0.1,
        max_depth: int = 6,
        num_leaves: int = 31,
        min_child: float = 1.0,
        subsample: float = 1.0,
        colsample: float = 1.0,
        reg_lambda: float = 1.0,
        seed: int = 0,
    ) -> None:
        self.library = library
        self.n_estimators = n_estimators
        self.learning_rate = learning_rate
        self.max_depth = max_depth
        self.num_leaves = num_leaves
        self.min_child = min_child
        self.subsample = subsample
        self.colsample = colsample
        self.reg_lambda = reg_lambda
        self.seed = seed

    # --- training --------------------------------------------------------------------------------------

    def _objective(self, n_classes: int) -> dict[str, Any]:
        xgb = self.library == "xgboost"
        if not self._classifier:
            return {"objective": "reg:squarederror"} if xgb else {"objective": "regression"}
        if n_classes == 2:
            return {"objective": "binary:logistic"} if xgb else {"objective": "binary"}
        return (
            {"objective": "multi:softprob", "num_class": n_classes}
            if xgb
            else {"objective": "multiclass", "num_class": n_classes}
        )

    def _fit(self, X: np.ndarray, y: np.ndarray, n_classes: int) -> None:
        X = np.asarray(X, dtype=np.float64)
        obj = self._objective(n_classes)
        if self.library == "xgboost":
            import xgboost as xgb

            params = {
                **obj,
                "eta": self.learning_rate,
                "max_depth": self.max_depth,
                "min_child_weight": self.min_child,
                "subsample": self.subsample,
                "colsample_bytree": self.colsample,
                "lambda": self.reg_lambda,
                "tree_method": "hist",
                "nthread": 1,
                "seed": int(self.seed),
                "verbosity": 0,
            }
            self.booster_ = xgb.train(params, xgb.DMatrix(X, label=y), num_boost_round=self.n_estimators)
        else:
            import lightgbm as lgb

            params = {
                **obj,
                "learning_rate": self.learning_rate,
                "num_leaves": self.num_leaves,
                "max_depth": -1 if self.max_depth <= 0 else self.max_depth,
                "min_child_samples": max(1, int(self.min_child)),
                "bagging_fraction": self.subsample,
                "bagging_freq": 1 if self.subsample < 1 else 0,
                "feature_fraction": self.colsample,
                "lambda_l2": self.reg_lambda,
                "num_threads": 1,
                "seed": int(self.seed),
                "deterministic": True,
                "force_row_wise": True,
                "verbosity": -1,
            }
            self.booster_ = lgb.train(params, lgb.Dataset(X, label=y), num_boost_round=self.n_estimators)
        self.rounds_ = self.n_estimators
        self.n_features_in_ = X.shape[1]

    def _raw(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=np.float64)
        if self.library == "xgboost":
            return np.asarray(self.booster_.inplace_predict(X))
        return np.asarray(self.booster_.predict(X))

    # --- smaller versions --------------------------------------------------------------------------------

    def with_rounds(self, k: int) -> _Boosted:
        """A copy whose booster keeps only the first ``k`` boosting rounds (a genuinely smaller model)."""
        small = copy.copy(self)
        if self.library == "xgboost":
            small.booster_ = self.booster_[:k]
        else:
            import lightgbm as lgb

            small.booster_ = lgb.Booster(model_str=self.booster_.model_to_string(num_iteration=k))
        small.rounds_ = k
        return small


class BoostedClassifier(ClassifierMixin, _Boosted):
    _classifier = True

    def fit(self, X: np.ndarray, y: np.ndarray) -> BoostedClassifier:
        self.encoder_ = LabelEncoder().fit(y)
        self.classes_ = self.encoder_.classes_
        self._fit(X, self.encoder_.transform(y), len(self.classes_))
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        p = self._raw(X)
        if p.ndim == 1:  # binary: probability of the second class
            return np.column_stack([1 - p, p])
        return p

    def predict(self, X: np.ndarray) -> np.ndarray:
        return self.encoder_.inverse_transform(np.argmax(self.predict_proba(X), axis=1))


class BoostedRegressor(RegressorMixin, _Boosted):
    def fit(self, X: np.ndarray, y: np.ndarray) -> BoostedRegressor:
        self._fit(X, np.asarray(y, dtype=np.float64), 0)
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        return self._raw(X)


# --- plugins -----------------------------------------------------------------------------------------------


class XgbParams(_P):
    n_estimators: int = Field(200, ge=10, le=2000, description="Boosting rounds.")
    learning_rate: float = Field(0.1, gt=0, le=1)
    max_depth: int = Field(6, ge=1, le=16, description="Depth of each tree.")
    min_child_weight: float = Field(1.0, ge=0)
    subsample: float = Field(1.0, gt=0, le=1, description="Share of rows each tree sees (seeded).")
    colsample_bytree: float = Field(1.0, gt=0, le=1, description="Share of columns each tree sees (seeded).")
    reg_lambda: float = Field(1.0, ge=0, description="L2 penalty on leaf weights.")


class LgbmParams(_P):
    n_estimators: int = Field(200, ge=10, le=2000, description="Boosting rounds.")
    learning_rate: float = Field(0.1, gt=0, le=1)
    num_leaves: int = Field(31, ge=2, le=1024, description="Leaves per tree (trees grow leaf-wise).")
    max_depth: int = Field(-1, ge=-1, le=32, description="-1 for no limit.")
    min_child_samples: int = Field(20, ge=1, le=1000, description="Fewest rows in a leaf.")
    subsample: float = Field(1.0, gt=0, le=1, description="Share of rows each round sees (seeded).")
    colsample_bytree: float = Field(1.0, gt=0, le=1, description="Share of columns each tree sees (seeded).")
    reg_lambda: float = Field(0.0, ge=0, description="L2 penalty on leaf weights.")


def _xgb(p: XgbParams, seed: int) -> dict[str, Any]:
    return dict(
        library="xgboost",
        n_estimators=p.n_estimators,
        learning_rate=p.learning_rate,
        max_depth=p.max_depth,
        min_child=p.min_child_weight,
        subsample=p.subsample,
        colsample=p.colsample_bytree,
        reg_lambda=p.reg_lambda,
        seed=seed,
    )


def _lgbm(p: LgbmParams, seed: int) -> dict[str, Any]:
    return dict(
        library="lightgbm",
        n_estimators=p.n_estimators,
        learning_rate=p.learning_rate,
        max_depth=p.max_depth,
        num_leaves=p.num_leaves,
        min_child=p.min_child_samples,
        subsample=p.subsample,
        colsample=p.colsample_bytree,
        reg_lambda=p.reg_lambda,
        seed=seed,
    )


_XGB_DESC = (
    "Gradient-boosted trees grown level by level with second-order (Newton) steps and L2-regularised leaf weights, "
    "using the XGBoost library's histogram method. Single-threaded and seeded."
)
_LGBM_DESC = (
    "Gradient-boosted trees grown leaf by leaf on binned features, using the LightGBM library in its deterministic "
    "mode. Single-threaded and seeded."
)
C, R = PluginKind.CLASSIFIER, PluginKind.REGRESSOR


@_reg(
    C,
    "xgboost",
    "XGBoost",
    "Regularised gradient-boosted trees (XGBoost library).",
    XgbParams,
    description=_XGB_DESC,
    references=[XGB_REF],
    tags=["boosting"],
)
class XgbC(Model):
    def estimator(self, seed: int) -> Any:
        return BoostedClassifier(**_xgb(self.p, seed))


@_reg(
    R,
    "xgboost",
    "XGBoost",
    "Regularised gradient-boosted regression trees (XGBoost library).",
    XgbParams,
    description=_XGB_DESC,
    references=[XGB_REF],
    tags=["boosting"],
)
class XgbR(Model):
    def estimator(self, seed: int) -> Any:
        return BoostedRegressor(**_xgb(self.p, seed))


@_reg(
    C,
    "lightgbm",
    "LightGBM",
    "Leaf-wise gradient-boosted trees (LightGBM library).",
    LgbmParams,
    description=_LGBM_DESC,
    references=[LGBM_REF],
    tags=["boosting"],
)
class LgbmC(Model):
    def estimator(self, seed: int) -> Any:
        return BoostedClassifier(**_lgbm(self.p, seed))


@_reg(
    R,
    "lightgbm",
    "LightGBM",
    "Leaf-wise gradient-boosted regression trees (LightGBM library).",
    LgbmParams,
    description=_LGBM_DESC,
    references=[LGBM_REF],
    tags=["boosting"],
)
class LgbmR(Model):
    def estimator(self, seed: int) -> Any:
        return BoostedRegressor(**_lgbm(self.p, seed))
