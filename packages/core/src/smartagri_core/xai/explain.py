"""Global explanation of a trained model: Shapley values over many rows, and partial dependence.

The model is trained exactly as a saved ML lab version (same data preparation, parameters and seed). For a seeded
sample of rows, each prediction is split into input contributions (:func:`.shapley.shapley`); for classification
the explained output is the probability of the class predicted for that row. Summaries:

* importance: mean absolute contribution per input (how much an input moves predictions, in either direction);
* direction: contributions against the input's value for every explained row (a "beeswarm" summary);
* partial dependence: the average prediction as one input is varied over its observed range, with individual
  curves for some rows (ICE), which show whether the effect is the same for every row.
"""

from __future__ import annotations

import time
import warnings
from typing import Any

import numpy as np
from pydantic import Field

from smartagri_core import __version__
from smartagri_core.ml.data import dataset_info, finite, subsample
from smartagri_core.ml.lab import MlLabParams, prepare, train_final
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, register
from smartagri_core.status import CapabilityStatus
from smartagri_core.xai.shapley import EXACT_LIMIT, grid_for, partial_dependence, shapley


class ExplainParams(MlLabParams):
    model: str = Field("random_forest", description="Model key to train and explain.")
    rows: int = Field(60, ge=5, le=500, description="Rows whose predictions are explained (seeded sample).")
    background: int = Field(30, ge=5, le=200, description="Training rows used as the reference for 'average'.")
    permutations: int = Field(100, ge=10, le=2000, description="Orderings sampled when there are more than 10 inputs.")
    pdp_features: list[str] = Field(default_factory=list, max_length=6, description="Inputs for partial dependence.")


@register(
    kind=PluginKind.ANALYSIS,
    key="explain_model",
    name="Explain a model",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Shapley values over a sample of rows and partial dependence for a model trained as in the ML lab.",
    description=(
        "Model-agnostic: exact Shapley values for up to 10 inputs, seeded antithetic sampling otherwise; mean "
        "absolute contribution per input, contribution against input value, partial dependence with individual "
        "curves, and a check that contributions add up to each prediction."
    ),
    params=ExplainParams,
    layers=["fog", "cloud"],
    references=[
        "Lundberg & Lee, A unified approach to interpreting model predictions, NeurIPS 2017.",
        "Štrumbelj & Kononenko, Explaining prediction models and individual predictions with feature "
        "contributions, Knowl. Inf. Syst. 41 (2014) 647-665.",
        "Friedman, Greedy function approximation: a gradient boosting machine, Ann. Stat. 29 (2001).",
        "Goldstein et al., Peeking inside the black box: individual conditional expectation plots, JCGS 24 (2015).",
    ],
    phase=7,
    tags=["xai", "ml", "analysis"],
)
class ExplainModel:
    def __init__(self, params: ExplainParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        progress(0.02, "Training the model")
        prep = prepare(p)
        tm = train_final(p, p.model)
        frame = prep.frame
        cols = frame.columns
        d = len(cols)
        bg = frame.X[subsample(frame.n, p.background, p.seed)]
        rows = subsample(frame.n, p.rows, p.seed + 1)
        X = frame.X[rows]
        classification = prep.task == "classification"
        phi = np.zeros((rows.size, d))
        se = np.zeros((rows.size, d))
        base = np.zeros(rows.size)
        value = np.zeros(rows.size)
        explained_class: list[str | None] = []
        pred = tm.pipeline.predict(X)
        method = ""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for i in range(rows.size):
                cls = str(pred[i]) if classification else None
                f, _ = tm.output(cls)
                r = shapley(f, X[i], bg, permutations=p.permutations, seed=p.seed + i)
                phi[i], se[i], base[i], value[i] = r["phi"], r["se"], r["base"], r["fx"]
                explained_class.append(cls)
                method = r["method"]
                progress(0.05 + 0.75 * (i + 1) / rows.size, f"Explaining row {i + 1} of {rows.size}")
        importance = np.abs(phi).mean(axis=0)
        order = np.argsort(-importance)
        residual = float(np.max(np.abs(base + phi.sum(axis=1) - value))) if rows.size else 0.0

        def shown(j: int, v: Any) -> Any:
            if j in frame.numeric:
                x = float(v)
                return None if np.isnan(x) else x
            return v

        def scaled(j: int) -> list[float | None]:
            if j not in frame.numeric:
                return [None] * rows.size
            v = X[:, j].astype(float)
            ok = ~np.isnan(v)
            out: list[float | None] = [None] * rows.size
            if ok.sum() > 1:
                ranks = np.argsort(np.argsort(v[ok]))
                for k, idx in enumerate(np.flatnonzero(ok)):
                    out[idx] = float(ranks[k] / max(ok.sum() - 1, 1))
            return out

        features = [
            {
                "name": cols[j],
                "type": "number" if j in frame.numeric else "category",
                "importance": float(importance[j]),
                "mean_contribution": float(phi[:, j].mean()),
                "points": [
                    {"value": shown(j, X[i, j]), "scaled": s, "contribution": float(phi[i, j])}
                    for i, s in zip(range(rows.size), scaled(j), strict=True)
                ],
            }
            for j in order
        ]
        progress(0.85, "Partial dependence")
        pdp_cols = [c for c in p.pdp_features if c in cols] or [cols[j] for j in order[:3]]
        pdp_bg = frame.X[subsample(frame.n, 100, p.seed + 2)]
        model_classes = [str(c) for c in tm.pipeline.classes_] if classification else []

        def f_multi(rows_: np.ndarray) -> np.ndarray:
            if classification:
                return tm.pipeline.predict_proba(rows_)
            return np.asarray(tm.pipeline.predict(rows_), dtype=float).reshape(-1, 1)

        pdps = []
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for c in pdp_cols:
                j = cols.index(c)
                grid = grid_for(frame.X[:, j], j in frame.numeric)
                if len(grid) < 2:
                    continue
                pd_ = partial_dependence(f_multi, pdp_bg, j, grid)
                pdps.append({"feature": c, "type": "number" if j in frame.numeric else "category", **pd_})
        name = tm.pipeline.named_steps["model"].__class__.__name__
        notes = list(prep.notes) + [
            "Contributions treat inputs as independent: with strongly correlated inputs, some evaluated combinations "
            "are unrealistic and the credit is split between the correlated inputs.",
            "Explanations describe what the model does, not what causes yields or diseases in the field.",
        ]
        if d > EXACT_LIMIT:
            notes.append(
                f"With {d} inputs, contributions were estimated from {p.permutations} sampled orderings per row."
            )
        return {
            "kind": "xai.global",
            "title": f"Explanation of {p.model} predicting {p.target}",
            "data_origin": p.source.origin if p.source else "real",
            "dataset": dataset_info(p.source, prep.digest, prep.table),  # type: ignore[arg-type]
            "params": p.model_dump(mode="json", exclude={"source"}),
            "data": frame.describe(),
            "task": prep.task,
            "target": p.target,
            "model": {"key": p.model, "estimator": name},
            "classes": model_classes,
            "explained": "probability of the predicted class" if classification else f"predicted {p.target}",
            "method": method,
            "rows": int(rows.size),
            "background": int(bg.shape[0]),
            "base_mean": finite(float(base.mean())) if rows.size else None,
            "residual": residual,
            "features": features,
            "pdp": pdps,
            "notes": notes,
            "summary": {"model": p.model, "rows": int(rows.size), "top": cols[order[0]] if d else None},
            "provenance": {"smartagri_core": __version__, "dataset_sha256": prep.digest},
            "runtime_s": time.perf_counter() - t0,
        }
