"""ML lab: compare classifiers or regressors on a registered dataset with seeded repeated k-fold cross-validation.

Protocol (the same for every model, so the comparison is fair):

* rows without a target value are left out; for classification, classes with fewer rows than folds are left out
  (stratified folds need at least one row of each class per fold), and both are reported;
* one set of seeded, stratified (classification) folds, repeated ``repeats`` times, is shared by all models;
* imputation, encoding and scaling are fitted on each training fold only (no leakage into the test fold);
* each metric is reported as the mean over all folds with a *corrected* 95% CI, and every model is tested against
  the reference model with the corrected resampled t-test (Nadeau & Bengio 2003), Holm-corrected;
* there is no hyperparameter tuning: tuning on the same folds would bias the comparison (nested CV is planned).

The fitted models are not stored. A saved model version is re-trained on demand from the same dataset (checked by
its SHA-256), parameters and seed, which gives the same model (see :func:`train_final`).
"""

from __future__ import annotations

import math
import pickle
import time
import warnings
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
import sklearn
from pydantic import Field, model_validator
from sklearn.base import clone
from sklearn.exceptions import ConvergenceWarning, UndefinedMetricWarning
from sklearn.inspection import permutation_importance
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    get_scorer,
    mean_absolute_error,
    precision_recall_fscore_support,
    r2_score,
    roc_auc_score,
    root_mean_squared_error,
)
from sklearn.model_selection import RepeatedKFold, RepeatedStratifiedKFold, StratifiedGroupKFold
from sklearn.pipeline import Pipeline

from smartagri_core import __version__
from smartagri_core.data.tables import Table, to_number
from smartagri_core.ml.data import (
    Frame,
    TabularParams,
    build_frame,
    column_types,
    column_values,
    dataset_info,
    finite,
    label_text,
    load_source,
    preprocessor,
    subsample,
)
from smartagri_core.ml.models import BASELINES, DEFAULT_MODELS, build_estimator
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, PluginNotFoundError, get_registry, register
from smartagri_core.stats import compare_cv_to_reference, cv_summary, summarize
from smartagri_core.status import CapabilityStatus

Task = Literal["classification", "regression"]

# key -> (label, higher is better, task)
METRICS: dict[str, tuple[str, bool, Task]] = {
    "f1_macro": ("Macro F1", True, "classification"),
    "accuracy": ("Accuracy", True, "classification"),
    "balanced_accuracy": ("Balanced accuracy", True, "classification"),
    "roc_auc": ("ROC AUC", True, "classification"),
    "rmse": ("RMSE", False, "regression"),
    "mae": ("MAE", False, "regression"),
    "r2": ("R²", True, "regression"),
}
PRIMARY = {"classification": "f1_macro", "regression": "rmse"}
SCORER = {"classification": "f1_macro", "regression": "neg_root_mean_squared_error"}
MAX_POINTS = 1500
BACKGROUND_ROWS = 50


class MlLabParams(TabularParams):
    target: str = Field("", description="Column to predict.")
    task: Literal["auto", "classification", "regression"] = Field(
        "auto", description="Auto: text targets and whole-number targets with at most 10 values are classes."
    )
    models: list[str] = Field(
        default_factory=list, max_length=12, description="Model keys. Empty: the default set for the task."
    )
    model_params: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Parameters per model key, for example {'random_forest': {'n_estimators': 500}}.",
    )
    reference: str | None = Field(
        None, description="Model the others are tested against. Empty: the best by the main metric."
    )
    folds: int = Field(5, ge=2, le=20, description="Folds per repetition.")
    repeats: int = Field(5, ge=1, le=20, description="Repetitions with differently seeded folds.")
    importance: bool = Field(True, description="Permutation importance of the inputs for the reference model.")

    @model_validator(mode="after")
    def _check(self) -> MlLabParams:
        if len(set(self.models)) != len(self.models):
            raise ValueError("Each model may appear only once")
        if self.reference and self.models and self.reference not in self.models:
            raise ValueError("The reference model must be one of the models")
        if self.target and self.target in self.features:
            raise ValueError("The target cannot also be an input column")
        reg = get_registry()
        reg.ensure_loaded()
        for key in self.models:
            if not any(_exists(kind, key) for kind in ("classifier", "regressor")):
                raise ValueError(f"Unknown or unavailable model: {key}")
        return self


def _exists(kind: str, key: str) -> bool:
    try:
        return get_registry().get(f"{kind}:{key}").runnable
    except (KeyError, PluginNotFoundError):
        return False


@dataclass
class Prepared:
    table: Table
    digest: str
    task: Task
    frame: Frame
    y: np.ndarray
    classes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    groups: np.ndarray | None = None  # rows of one group (for example one leaf) never span train and test
    importance_groups: dict[str, list[int]] | None = None  # permute these columns together (feature families)


def decide_task(table: Table, target: str, requested: str) -> Task:
    if requested in ("classification", "regression"):
        return requested  # type: ignore[return-value]
    kind = column_types(table).get(target)
    if kind != "number":
        return "classification"
    nums = [to_number(v) for v in column_values(table, target)]
    present = [x for x in nums if x is not None]
    if present and all(x.is_integer() for x in present) and len(set(present)) <= 10:
        return "classification"
    return "regression"


def prepare(p: MlLabParams) -> Prepared:
    """Load and type the dataset exactly as the lab does (shared with :func:`train_final`)."""
    if not p.target:
        raise ValueError("Choose the column to predict (target)")
    table, digest = load_source(p.source)
    task = decide_task(table, p.target, p.task)
    raw = column_values(table, p.target)
    notes: list[str] = []
    if task == "regression":
        nums = [to_number(v) for v in raw]
        bad = sum(1 for v, x in zip(raw, nums, strict=True) if v is not None and x is None)
        if bad:
            notes.append(f"{bad} target values are not numbers and were left out.")
        mask = np.array([x is not None for x in nums])
        y_all = np.array([x if x is not None else math.nan for x in nums], dtype=float)
    else:
        labels = [None if v is None else label_text(v) for v in raw]
        counts = Counter(v for v in labels if v is not None)
        rare = sorted(c for c, k in counts.items() if k < p.folds)
        if rare:
            notes.append(
                f"Left out {len(rare)} class(es) with fewer than {p.folds} rows (one per fold is needed): "
                + ", ".join(rare[:10])
                + (" ..." if len(rare) > 10 else "")
            )
        mask = np.array([v is not None and counts[v] >= p.folds for v in labels])
        y_all = np.array([v if v is not None else "" for v in labels], dtype=object)
    missing = sum(1 for v in raw if v is None)
    if missing:
        notes.append(f"{missing} rows without a target value were left out.")
    frame = build_frame(table, p.features, exclude=(p.target,), row_mask=mask)
    y = y_all[mask]
    if task == "classification":
        y = y.astype(str)
        classes = sorted(set(y.tolist()))
        if len(classes) < 2:
            raise ValueError("The target needs at least two classes with enough rows")
    else:
        classes = []
        if np.nanstd(y) == 0:
            raise ValueError("The target has the same value in every row")
    if frame.n < 2 * p.folds:
        raise ValueError(f"Only {frame.n} usable rows; at least {2 * p.folds} are needed for {p.folds} folds")
    return Prepared(table, digest, task, frame, y, classes, notes + frame.notes)


def _pipeline(prep: Prepared, p: Any, kind: str, key: str) -> Pipeline:
    return Pipeline(
        [
            ("prep", preprocessor(prep.frame, p.impute, p.scaling)),
            ("model", build_estimator(kind, key, p.model_params.get(key), p.seed)),
        ]
    )


def _scores(task: Task, est: Any, X: np.ndarray, y: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    if task == "regression":
        return {
            "rmse": float(root_mean_squared_error(y, pred)),
            "mae": float(mean_absolute_error(y, pred)),
            "r2": float(r2_score(y, pred)),
        }
    out = {
        "accuracy": float(accuracy_score(y, pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y, pred)),
        "f1_macro": float(f1_score(y, pred, average="macro", zero_division=0)),
        "roc_auc": math.nan,
    }
    if hasattr(est, "predict_proba"):
        try:
            proba = est.predict_proba(X)
            classes = list(est.classes_)
            if len(classes) == 2:
                out["roc_auc"] = float(roc_auc_score(y == classes[1], proba[:, 1]))
            else:
                out["roc_auc"] = float(roc_auc_score(y, proba, multi_class="ovr", average="macro", labels=classes))
        except ValueError:
            pass
    return out


@register(
    kind=PluginKind.ANALYSIS,
    key="ml_lab",
    name="ML lab: model comparison",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Compares classifiers or regressors on a registered dataset with seeded repeated k-fold cross-validation.",
    description=(
        "Identical seeded folds for every model; preprocessing fitted inside each training fold; mean and corrected "
        "95% CI per metric; corrected resampled t-tests against a reference model (Holm); confusion matrices, "
        "per-class scores, permutation importance, training and prediction time and model size."
    ),
    params=MlLabParams,
    layers=["fog", "cloud"],
    inputs=["A registered tabular dataset"],
    outputs=[
        "Leaderboard with corrected CIs",
        "Tests against the reference model",
        "Confusion matrices",
        "Input importance",
    ],
    references=[
        "Nadeau & Bengio, Inference for the generalization error, Machine Learning 52 (2003) 239-281.",
        "Bouckaert & Frank, Evaluating the replicability of significance tests for comparing learning "
        "algorithms, PAKDD 2004.",
    ],
    phase=6,
    tags=["ml", "analysis"],
)
class MlLab:
    def __init__(self, params: MlLabParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t_start = time.perf_counter()
        p = self.p
        progress(0.01, "Reading the dataset")
        prep = prepare(p)
        result = evaluate(prep, p, progress)
        result = {
            "title": f"ML lab: predicting {p.target}",
            "data_origin": p.source.origin if p.source else "real",
            "dataset": dataset_info(p.source, prep.digest, prep.table),  # type: ignore[arg-type]
            "params": p.model_dump(mode="json", exclude={"source"}),
            **result,
        }
        result["runtime_s"] = time.perf_counter() - t_start
        progress(1.0, "Done")
        return result


def splits_for(prep: Prepared, folds: int, repeats: int, seed: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """The seeded folds every model shares. With groups, each repetition is a shuffled stratified group k-fold."""
    X, y = prep.frame.X, prep.y
    if prep.groups is not None:
        out: list[tuple[np.ndarray, np.ndarray]] = []
        for r in range(repeats):
            cv = StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=seed + r)
            out += list(cv.split(X, y, prep.groups))
        return out
    cv = (
        RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=seed)
        if prep.task == "classification"
        else RepeatedKFold(n_splits=folds, n_repeats=repeats, random_state=seed)
    )
    return list(cv.split(X, y))


def evaluate(
    prep: Prepared, p: Any, progress: ProgressReporter = null_progress, oof_out: dict[str, np.ndarray] | None = None
) -> dict[str, Any]:
    """Cross-validate the chosen models on prepared data. ``p`` carries models, model_params, reference, folds,
    repeats, seed, impute, scaling, importance and target (MlLabParams or an analysis with the same fields)."""
    task, frame, y = prep.task, prep.frame, prep.y
    kind = "classifier" if task == "classification" else "regressor"
    models = list(p.models or DEFAULT_MODELS[task])
    missing = [m for m in models if not _exists(kind, m)]
    if missing:
        raise ValueError(f"Not available as a {kind}: {', '.join(missing)} (the target makes this a {task} task)")
    reg = get_registry()
    names = {m: reg.get(f"{kind}:{m}").name for m in models}
    metrics = [k for k, v in METRICS.items() if v[2] == task]
    pipes = {m: _pipeline(prep, p, kind, m) for m in models}
    X = frame.X
    splits = splits_for(prep, p.folds, p.repeats, p.seed)
    ratio = 1.0 / (p.folds - 1)
    scores = {m: {k: [] for k in metrics} for m in models}
    fit_s = {m: [] for m in models}
    pred_ms = {m: [] for m in models}
    size = {}
    oof = {m: np.empty(frame.n, dtype=object if task == "classification" else float) for m in models}
    warned: Counter[str] = Counter()
    total = len(splits) * len(models)
    done = 0
    for i, (tr, te) in enumerate(splits):
        for m in models:
            est = clone(pipes[m])
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ConvergenceWarning)
                warnings.simplefilter("ignore", UndefinedMetricWarning)
                t0 = time.perf_counter()
                est.fit(X[tr], y[tr])
                t1 = time.perf_counter()
                pred = est.predict(X[te])
                t2 = time.perf_counter()
                s = _scores(task, est, X[te], y[te], pred)
            if any(issubclass(w.category, ConvergenceWarning) for w in caught):
                warned[m] += 1
            fit_s[m].append(t1 - t0)
            pred_ms[m].append((t2 - t1) * 1000.0 * 1000.0 / max(len(te), 1))
            for k in metrics:
                scores[m][k].append(s[k])
            if i < p.folds:
                oof[m][te] = pred
            if i == 0:
                size[m] = len(pickle.dumps(est))
            done += 1
            progress(0.02 + 0.88 * done / total, f"Fold {i + 1} of {len(splits)}: {names[m]}")

    if oof_out is not None:
        oof_out.update(oof)
    primary = PRIMARY[task]
    hib = METRICS[primary][1]
    table = {m: {k: cv_summary(scores[m][k], ratio) for k in metrics} for m in models}

    def key_of(m: str) -> float:
        v = table[m][primary]["mean"]
        return -math.inf if math.isnan(v) else (v if hib else -v)

    reference = p.reference if p.reference in models else max(models, key=key_of)
    tests = (
        {
            k: compare_cv_to_reference({m: scores[m][k] for m in models}, reference, METRICS[k][1], ratio)
            for k in metrics
        }
        if len(models) > 1
        else None
    )
    notes = list(prep.notes)
    for m, c in warned.items():
        notes.append(f"{names[m]} did not converge in {c} of {len(splits)} folds; consider more iterations.")
    if all(math.isnan(v) for m in models for v in scores[m].get("roc_auc", [0.0])):
        notes.append("ROC AUC could not be computed (no model gave class probabilities).")

    result: dict[str, Any] = {
        "kind": "ml.benchmark",
        "task": task,
        "target": p.target,
        "data": frame.describe(),
        "cv": {
            "folds": p.folds,
            "repeats": p.repeats,
            "splits": len(splits),
            "test_train_ratio": ratio,
            "seed": p.seed,
            "stratified": task == "classification",
            "grouped": prep.groups is not None,
        },
        "metrics": [{"key": k, "label": METRICS[k][0], "higher_is_better": METRICS[k][1]} for k in metrics],
        "primary": primary,
        "models": [
            {
                "key": m,
                "name": names[m],
                "params": reg.get(f"{kind}:{m}").validate_params(p.model_params.get(m) or {}).model_dump(mode="json"),
            }
            for m in models
        ],
        "scores": scores,
        "table": table,
        "timing": {
            m: {"fit_s": summarize(fit_s[m]), "predict_ms_per_1000": summarize(pred_ms[m]), "size_bytes": size[m]}
            for m in models
        },
        "reference": reference,
        "baseline": BASELINES[task] if BASELINES[task] in models else None,
        "tests": tests,
        "notes": notes,
    }
    if task == "classification":
        labels = prep.classes
        result["classes"] = labels
        result["class_counts"] = {c: int(n) for c, n in sorted(Counter(y.tolist()).items())}
        result["confusion"] = {m: confusion_matrix(y, oof[m].astype(str), labels=labels).tolist() for m in models}
        per_class = {}
        for m in models:
            pr, rc, f1, sup = precision_recall_fscore_support(y, oof[m].astype(str), labels=labels, zero_division=0)
            per_class[m] = {
                c: {"precision": float(a), "recall": float(b), "f1": float(f), "support": int(s)}
                for c, a, b, f, s in zip(labels, pr, rc, f1, sup, strict=True)
            }
        result["per_class"] = per_class
    else:
        idx = subsample(frame.n, MAX_POINTS, p.seed)
        result["points"] = {
            "actual": [float(v) for v in y[idx]],
            "predicted": {m: [finite(float(v)) for v in oof[m][idx]] for m in models},
        }
    result["oof_note"] = (
        "Confusion matrices and predicted-vs-actual points use the out-of-fold predictions of the first repetition."
    )
    if p.importance:
        progress(0.92, f"Input importance for {names[reference]}")
        result["importance"] = _importance(prep, p, kind, reference, splits[: p.folds])
    best = table[reference][primary]
    result["summary"] = {
        "task": task,
        "rows": frame.n,
        "models": len(models),
        "reference": names[reference],
        primary: finite(best["mean"]),
    }
    result["provenance"] = {
        "smartagri_core": __version__,
        "scikit_learn": sklearn.__version__,
        "numpy": np.__version__,
        "dataset_sha256": prep.digest,
    }
    return result


def _group_importance(
    prep: Prepared, p: Any, kind: str, model: str, splits: list[tuple[np.ndarray, np.ndarray]]
) -> dict[str, Any]:
    """Permutation importance of feature families: the columns of a family are shuffled together."""
    groups = prep.importance_groups or {}
    X, y = prep.frame.X, prep.y
    scorer = get_scorer(SCORER[prep.task])
    drops: dict[str, list[float]] = {g: [] for g in groups}
    for j, (tr, te) in enumerate(splits):
        est = _pipeline(prep, p, kind, model).fit(X[tr], y[tr])
        base = scorer(est, X[te], y[te])
        rng = np.random.default_rng([p.seed, j, 0x1A])
        for g, cols in groups.items():
            for _ in range(5):
                Xp = X[te].copy()
                order = rng.permutation(len(te))
                Xp[:, cols] = Xp[order][:, cols]
                drops[g].append(float(base - scorer(est, Xp, y[te])))
    rows = [{"name": g, "mean": float(np.mean(v)), "std": float(np.std(v, ddof=1))} for g, v in drops.items()]
    rows.sort(key=lambda r: -r["mean"])
    return {
        "model": model,
        "metric": PRIMARY[prep.task],
        "repeats": 5,
        "folds": len(splits),
        "features": rows,
        "grouped": True,
        "note": "Mean drop in the main metric when one family of measurements is shuffled in the held-out fold.",
    }


def _importance(
    prep: Prepared, p: Any, kind: str, model: str, splits: list[tuple[np.ndarray, np.ndarray]]
) -> dict[str, Any]:
    """Permutation importance on the held-out folds of the first repetition (drop in the main metric)."""
    if prep.importance_groups:
        return _group_importance(prep, p, kind, model, splits)
    X, y = prep.frame.X, prep.y
    per_col: list[list[float]] = [[] for _ in prep.frame.columns]
    for j, (tr, te) in enumerate(splits):
        est = _pipeline(prep, p, kind, model).fit(X[tr], y[tr])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            r = permutation_importance(
                est, X[te], y[te], scoring=SCORER[prep.task], n_repeats=5, random_state=p.seed + j, n_jobs=1
            )
        for c in range(len(per_col)):
            per_col[c] += [float(v) for v in r.importances[c]]
    rows = [
        {"name": name, "mean": float(np.mean(v)), "std": float(np.std(v, ddof=1)) if len(v) > 1 else 0.0}
        for name, v in zip(prep.frame.columns, per_col, strict=True)
    ]
    rows.sort(key=lambda r: -r["mean"])
    return {
        "model": model,
        "metric": PRIMARY[prep.task],
        "repeats": 5,
        "folds": len(splits),
        "features": rows,
        "note": "Mean drop in the main metric when one input column is shuffled in the held-out fold.",
    }


# --- saved model versions: deterministic re-training and prediction ------------------------------------


@dataclass
class TrainedModel:
    pipeline: Pipeline
    task: Task
    target: str
    columns: list[str]
    numeric: list[int]
    categorical: list[int]
    classes: list[str]
    categories: dict[str, list[str]]
    rows: int
    digest: str
    background: np.ndarray | None = None  # seeded sample of training rows, for explanations

    def to_matrix(self, records: list[dict[str, Any]]) -> tuple[np.ndarray, list[str]]:
        """Rows given as {column: value} in the model's column order. Unknown columns are ignored; missing values
        and categories not seen in training are treated as absent (and reported)."""
        n = len(records)
        X = np.empty((n, len(self.columns)), dtype=object)
        warn: list[str] = []
        given = set().union(*(r.keys() for r in records)) if records else set()
        absent = [c for c in self.columns if c not in given]
        if absent:
            warn.append(f"Not given, filled in as missing values: {', '.join(absent)}")
        unseen: dict[str, set[str]] = {}
        num = set(self.numeric)
        for i, rec in enumerate(records):
            for j, col in enumerate(self.columns):
                v = rec.get(col)
                if j in num:
                    x = to_number(v)
                    X[i, j] = math.nan if x is None else x
                else:
                    s = None if v is None or str(v).strip() == "" else str(v).strip()
                    X[i, j] = s
                    if s is not None and s not in self.categories.get(col, []):
                        unseen.setdefault(col, set()).add(s)
        for col, vals in unseen.items():
            warn.append(f"Values of {col} not seen in training (treated as absent): {', '.join(sorted(vals)[:5])}")
        return X, warn

    def predict(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        """Predict for new rows given as {column: value}. Unknown columns are ignored; missing ones are imputed."""
        X, warn = self.to_matrix(records)
        n = len(records)
        pred = self.pipeline.predict(X)
        out: list[dict[str, Any]] = []
        proba = (
            self.pipeline.predict_proba(X)
            if self.task == "classification" and hasattr(self.pipeline, "predict_proba")
            else None
        )
        model_classes = list(self.pipeline.classes_) if proba is not None else []
        for i in range(n):
            row: dict[str, Any] = {"prediction": str(pred[i]) if self.task == "classification" else float(pred[i])}
            if proba is not None:
                order = np.argsort(-proba[i])[:3]
                row["confidence"] = float(proba[i][order[0]])
                row["top"] = [{"class": str(model_classes[k]), "probability": float(proba[i][k])} for k in order]
            out.append(row)
        return {"predictions": out, "warnings": warn}

    def output(self, target_class: str | None) -> tuple[Any, str]:
        """The function explained: the probability of one class, or the predicted value."""
        if self.task == "classification":
            classes = [str(c) for c in self.pipeline.classes_]
            k = classes.index(target_class) if target_class in classes else 0
            return (lambda rows: self.pipeline.predict_proba(rows)[:, k]), f"probability of {classes[k]}"
        return (lambda rows: np.asarray(self.pipeline.predict(rows), dtype=float)), f"predicted {self.target}"

    def explain(self, record: dict[str, Any], target_class: str | None = None, seed: int = 0) -> dict[str, Any]:
        """Shapley contributions of each input column to one prediction (see :mod:`smartagri_core.xai.shapley`)."""
        from smartagri_core.xai.shapley import shapley

        if self.background is None:
            raise ValueError("This model has no background sample for explanations")
        X, warn = self.to_matrix([record])
        if self.task == "classification" and target_class is None:
            target_class = str(self.pipeline.predict(X)[0])
        f, label = self.output(target_class)
        r = shapley(f, X[0], self.background, permutations=200, seed=seed)
        rows = [
            {
                "feature": col,
                "value": None if X[0, j] is None or (isinstance(X[0, j], float) and math.isnan(X[0, j])) else X[0, j],
                "contribution": float(r["phi"][j]),
                "se": float(r["se"][j]),
            }
            for j, col in enumerate(self.columns)
        ]
        rows.sort(key=lambda c: -abs(c["contribution"]))
        return {
            "explained": label,
            "class": target_class,
            "base": r["base"],
            "value": r["fx"],
            "contributions": rows,
            "method": r["method"],
            "background_rows": int(self.background.shape[0]),
            "residual": float(r["base"] + float(np.sum(r["phi"])) - r["fx"]),
            "warnings": warn,
            "note": (
                "Each bar is how much that input moved this prediction away from the average prediction over "
                f"{self.background.shape[0]} training rows. Inputs are treated as independent."
            ),
        }


def train_final(params: MlLabParams, model: str) -> TrainedModel:
    """Fit one model of a lab run on all usable rows (same data preparation, parameters and seed)."""
    prep = prepare(params)
    kind = "classifier" if prep.task == "classification" else "regressor"
    if not _exists(kind, model):
        raise ValueError(f"{model} is not available as a {kind}")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        pipe = _pipeline(prep, params, kind, model).fit(prep.frame.X, prep.y)
    prep_step = pipe.named_steps["prep"]
    cats = {}
    if prep.frame.categorical:
        for j, values in zip(prep.frame.categorical, prep_step.encoder_.categories_, strict=True):
            cats[prep.frame.columns[j]] = [str(v) for v in values]
    return TrainedModel(
        pipe,
        prep.task,
        params.target,
        prep.frame.columns,
        prep.frame.numeric,
        prep.frame.categorical,
        prep.classes,
        cats,
        prep.frame.n,
        prep.digest,
        prep.frame.X[subsample(prep.frame.n, BACKGROUND_ROWS, params.seed)],
    )
