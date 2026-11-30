"""Classifiers and regressors (scikit-learn), registered as building blocks of the ML lab.

Each plugin turns its validated parameters and a seed into an unfitted sklearn estimator. Models with
randomness get the seed as ``random_state``, so the same seed and data give the same fitted model. Every
model runs on one CPU core (worker processes already run jobs in parallel on the laptop).

Baselines (majority class, mean value) are included on purpose: a model is only useful if it beats them.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.naive_bayes import GaussianNB
from sklearn.neighbors import KNeighborsClassifier, KNeighborsRegressor
from sklearn.neural_network import MLPClassifier, MLPRegressor
from sklearn.svm import SVC, SVR
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

from smartagri_core.registry import EmptyParams, PluginKind, get_registry, register
from smartagri_core.status import CapabilityStatus

IMPL = CapabilityStatus.IMPLEMENTED
LAYERS = ["fog", "cloud"]
SKLEARN = "Pedregosa et al., Scikit-learn: Machine Learning in Python, JMLR 12 (2011) 2825-2830."


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Model:
    """Base: ``estimator(seed)`` returns an unfitted sklearn estimator."""

    def __init__(self, params: BaseModel | None = None) -> None:
        self.p = params

    def estimator(self, seed: int) -> Any:  # pragma: no cover - overridden
        raise NotImplementedError


def build_estimator(kind: str, key: str, params: dict[str, Any] | None, seed: int) -> Any:
    return get_registry().create(f"{kind}:{key}", params or {}).estimator(seed)


def _reg(kind: PluginKind, key: str, name: str, summary: str, params: type[BaseModel] = EmptyParams, **meta: Any):
    return register(
        kind=kind,
        key=key,
        name=name,
        version="1.0.0",
        status=IMPL,
        summary=summary,
        params=params,
        layers=LAYERS,
        phase=6,
        references=[SKLEARN, *meta.pop("references", [])],
        tags=["ml", *meta.pop("tags", [])],
        **meta,
    )


C, R = PluginKind.CLASSIFIER, PluginKind.REGRESSOR


# --- baselines ------------------------------------------------------------------------------------------


@_reg(
    C,
    "majority",
    "Majority class (baseline)",
    "Always predicts the most common class. A model must beat it.",
    tags=["baseline"],
)
class Majority(Model):
    def estimator(self, seed: int) -> Any:
        return DummyClassifier(strategy="prior")


@_reg(R, "mean", "Mean value (baseline)", "Always predicts the training mean. A model must beat it.", tags=["baseline"])
class MeanBaseline(Model):
    def estimator(self, seed: int) -> Any:
        return DummyRegressor(strategy="mean")


# --- linear -----------------------------------------------------------------------------------------------


class LogisticParams(_P):
    C: float = Field(1.0, gt=0, description="Inverse regularisation strength (smaller: simpler model).")


@_reg(C, "logistic_regression", "Logistic Regression", "Linear classifier with L2 regularisation.", LogisticParams)
class Logistic(Model):
    def estimator(self, seed: int) -> Any:
        return LogisticRegression(C=self.p.C, max_iter=2000)


class RidgeParams(_P):
    alpha: float = Field(1.0, ge=0, description="L2 regularisation strength.")


@_reg(R, "ridge", "Ridge Regression", "Linear regression with L2 regularisation.", RidgeParams)
class RidgeModel(Model):
    def estimator(self, seed: int) -> Any:
        return Ridge(alpha=self.p.alpha)


# --- trees and ensembles ------------------------------------------------------------------------------


class TreeParams(_P):
    max_depth: int | None = Field(None, ge=1, le=100, description="Deepest split (empty: grow until leaves are pure).")
    min_samples_leaf: int = Field(1, ge=1, description="Fewest training rows in a leaf.")


@_reg(C, "decision_tree", "Decision Tree", "Single CART tree; easy to read, prone to overfitting.", TreeParams)
class TreeC(Model):
    def estimator(self, seed: int) -> Any:
        return DecisionTreeClassifier(
            max_depth=self.p.max_depth, min_samples_leaf=self.p.min_samples_leaf, random_state=seed
        )


@_reg(R, "decision_tree", "Decision Tree", "Single CART regression tree.", TreeParams)
class TreeR(Model):
    def estimator(self, seed: int) -> Any:
        return DecisionTreeRegressor(
            max_depth=self.p.max_depth, min_samples_leaf=self.p.min_samples_leaf, random_state=seed
        )


class ForestParams(TreeParams):
    n_estimators: int = Field(200, ge=10, le=2000, description="Number of trees.")


_BREIMAN = "Breiman, Random Forests, Machine Learning 45 (2001) 5-32."


@_reg(
    C,
    "random_forest",
    "Random Forest",
    "Bagged decision trees with random feature subsets.",
    ForestParams,
    references=[_BREIMAN],
)
class ForestC(Model):
    def estimator(self, seed: int) -> Any:
        p = self.p
        return RandomForestClassifier(
            n_estimators=p.n_estimators,
            max_depth=p.max_depth,
            min_samples_leaf=p.min_samples_leaf,
            random_state=seed,
            n_jobs=1,
        )


@_reg(
    R,
    "random_forest",
    "Random Forest",
    "Bagged regression trees with random feature subsets.",
    ForestParams,
    references=[_BREIMAN],
)
class ForestR(Model):
    def estimator(self, seed: int) -> Any:
        p = self.p
        return RandomForestRegressor(
            n_estimators=p.n_estimators,
            max_depth=p.max_depth,
            min_samples_leaf=p.min_samples_leaf,
            random_state=seed,
            n_jobs=1,
        )


class BoostParams(_P):
    max_iter: int = Field(200, ge=10, le=2000, description="Boosting rounds.")
    learning_rate: float = Field(0.1, gt=0, le=1)
    max_leaf_nodes: int = Field(31, ge=2, le=1024)


_HGB = (
    "Gradient boosting with histogram-binned features (scikit-learn's LightGBM-style implementation). "
    "The XGBoost and LightGBM libraries are available as separate models."
)


@_reg(
    C,
    "hist_gradient_boosting",
    "Gradient Boosting (histogram)",
    "Boosted trees on binned features.",
    BoostParams,
    description=_HGB,
)
class BoostC(Model):
    def estimator(self, seed: int) -> Any:
        p = self.p
        return HistGradientBoostingClassifier(
            max_iter=p.max_iter, learning_rate=p.learning_rate, max_leaf_nodes=p.max_leaf_nodes, random_state=seed
        )


@_reg(
    R,
    "hist_gradient_boosting",
    "Gradient Boosting (histogram)",
    "Boosted regression trees on binned features.",
    BoostParams,
    description=_HGB,
)
class BoostR(Model):
    def estimator(self, seed: int) -> Any:
        p = self.p
        return HistGradientBoostingRegressor(
            max_iter=p.max_iter, learning_rate=p.learning_rate, max_leaf_nodes=p.max_leaf_nodes, random_state=seed
        )


# --- kernels, neighbours, Bayes, neural network --------------------------------------------------------


class SvmParams(_P):
    C: float = Field(1.0, gt=0)
    kernel: Literal["rbf", "linear"] = "rbf"


@_reg(
    C,
    "svm",
    "Support Vector Machine",
    "Kernel SVM; class probabilities by Platt scaling (internal 5-fold). Slow on more than ~10 000 rows.",
    SvmParams,
)
class SvmC(Model):
    def estimator(self, seed: int) -> Any:
        # Platt scaling on 5 internal, unshuffled folds (deterministic); the SVC itself is refitted on all rows.
        return CalibratedClassifierCV(
            SVC(C=self.p.C, kernel=self.p.kernel, gamma="scale"), method="sigmoid", cv=5, ensemble=False
        )


class SvrParams(SvmParams):
    epsilon: float = Field(0.1, ge=0)


@_reg(R, "svr", "Support Vector Regression", "Kernel SVR. Slow on more than ~10 000 rows.", SvrParams)
class SvmR(Model):
    def estimator(self, seed: int) -> Any:
        return SVR(C=self.p.C, kernel=self.p.kernel, epsilon=self.p.epsilon, gamma="scale")


class KnnParams(_P):
    n_neighbors: int = Field(5, ge=1, le=200)
    weights: Literal["uniform", "distance"] = "uniform"


@_reg(C, "knn", "K-Nearest Neighbours", "Majority vote of the k closest training rows (needs scaling).", KnnParams)
class KnnC(Model):
    def estimator(self, seed: int) -> Any:
        return KNeighborsClassifier(n_neighbors=self.p.n_neighbors, weights=self.p.weights)


@_reg(R, "knn", "K-Nearest Neighbours", "Mean of the k closest training rows (needs scaling).", KnnParams)
class KnnR(Model):
    def estimator(self, seed: int) -> Any:
        return KNeighborsRegressor(n_neighbors=self.p.n_neighbors, weights=self.p.weights)


class NbParams(_P):
    var_smoothing: float = Field(1e-9, gt=0)


@_reg(
    C,
    "naive_bayes",
    "Naive Bayes (Gaussian)",
    "Assumes independent, normally distributed inputs per class; a fast, simple reference.",
    NbParams,
)
class NaiveBayes(Model):
    def estimator(self, seed: int) -> Any:
        return GaussianNB(var_smoothing=self.p.var_smoothing)


class MlpParams(_P):
    hidden: list[int] = Field(
        default_factory=lambda: [64], min_length=1, max_length=4, description="Neurons per hidden layer."
    )
    alpha: float = Field(1e-4, ge=0, description="L2 penalty.")
    max_iter: int = Field(500, ge=50, le=5000)


@_reg(
    C, "mlp", "Neural Network (MLP)", "Small fully connected network trained with Adam (CPU).", MlpParams, tags=["deep"]
)
class MlpC(Model):
    def estimator(self, seed: int) -> Any:
        return MLPClassifier(
            hidden_layer_sizes=tuple(self.p.hidden), alpha=self.p.alpha, max_iter=self.p.max_iter, random_state=seed
        )


@_reg(
    R,
    "mlp",
    "Neural Network (MLP)",
    "Small fully connected regression network trained with Adam (CPU).",
    MlpParams,
    tags=["deep"],
)
class MlpR(Model):
    def estimator(self, seed: int) -> Any:
        return MLPRegressor(
            hidden_layer_sizes=tuple(self.p.hidden), alpha=self.p.alpha, max_iter=self.p.max_iter, random_state=seed
        )


DEFAULT_MODELS = {
    "classification": [
        "majority",
        "logistic_regression",
        "decision_tree",
        "random_forest",
        "hist_gradient_boosting",
        "knn",
        "naive_bayes",
        "svm",
    ],
    "regression": ["mean", "ridge", "decision_tree", "random_forest", "hist_gradient_boosting", "knn", "svr"],
}
BASELINES = {"classification": "majority", "regression": "mean"}
