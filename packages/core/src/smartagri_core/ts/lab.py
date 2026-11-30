"""Forecasting lab: compares forecasters on daily series with rolling-origin, year-by-year evaluation.

For each test year (the last ``test_years`` calendar years) every model is trained on the windows that end before
that year, with the latest ``validation_share`` of them held back for early stopping, and tested on the windows
that start in it. The unit of comparison is one group (for example one site) in one test year: every model is
scored on exactly the same windows, and models are compared on these paired units with Holm-corrected Wilcoxon
signed-rank tests against a reference model and a Friedman test over all models.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from smartagri_core import __version__
from smartagri_core.ml.data import DatasetSource, dataset_info, load_source
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, get_registry, register
from smartagri_core.stats import compare, compare_to_reference, summarize
from smartagri_core.status import CapabilityStatus
from smartagri_core.ts import deep  # noqa: F401 - registers the deep models
from smartagri_core.ts import models as _models  # noqa: F401 - registers the forecasters
from smartagri_core.ts.data import Scaler, load_series, make_windows, year_folds, year_of

BASE_MODELS = ["persistence", "ridge", "lightgbm", "mlp"]
DEEP_MODELS = ["lstm", "gru", "transformer"]


def model_id(key: str) -> str | None:
    """The plugin id of a forecasting model key (forecasters first, then deep sequence models)."""
    reg = get_registry()
    reg.ensure_loaded()
    for kind in ("forecaster", "deep_model"):
        pid = f"{kind}:{key}"
        try:
            spec = reg.get(pid)
        except Exception:
            continue
        if kind == "deep_model" and "forecasting" not in spec.tags:
            continue
        return pid
    return None


def default_models() -> list[str]:
    reg = get_registry()
    reg.ensure_loaded()
    return BASE_MODELS + [k for k in DEEP_MODELS if reg.get(f"deep_model:{k}").runnable]


class ForecastParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str | None = Field(
        None, title="Dataset", description="A dataset registered on the Data acquisition page."
    )
    source: DatasetSource | None = Field(
        None, description="Filled in by the server from the dataset; set it yourself only from the command line."
    )
    date_column: str = Field("", description="Column with the day of each row.")
    target: str = Field("", description="Column to forecast.")
    inputs: list[str] = Field(default_factory=list, max_length=30, description="Other columns the models may read.")
    group_column: str | None = Field(
        None, description="Column naming separate series, such as a site. Empty: one series."
    )
    lookback: int = Field(30, ge=2, le=365, description="Days of history each forecast reads.")
    horizon: int = Field(7, ge=1, le=60, description="Days ahead to forecast.")
    test_years: int = Field(
        3, ge=1, le=10, description="The last calendar years, each tested after training on the years before it."
    )
    min_train_years: int = Field(2, ge=1, le=30)
    validation_share: float = Field(
        0.1, ge=0.02, le=0.3, description="Latest share of the training windows held back for early stopping."
    )
    models: list[str] = Field(default_factory=list, max_length=12, description="Model keys. Empty: the default set.")
    model_params: dict[str, dict[str, Any]] = Field(default_factory=dict, description="Parameters per model key.")
    reference: str | None = Field(None, description="Model the others are tested against. Empty: the lowest RMSE.")
    seed: int = Field(1, ge=0, description="Seed for every random choice; the same seed gives the same result.")

    @model_validator(mode="after")
    def _check(self) -> ForecastParams:
        if len(set(self.models)) != len(self.models):
            raise ValueError("Each model may appear only once")
        reg = get_registry()
        for key in self.models:
            pid = model_id(key)
            if pid is None:
                raise ValueError(f"Unknown forecasting model: {key}")
            spec = reg.get(pid)
            if not spec.runnable:
                raise ValueError(f"{spec.name} cannot run here: {spec.summary}")
        if self.reference and self.models and self.reference not in self.models:
            raise ValueError("The reference model must be one of the models")
        return self


def _rmse(e: np.ndarray, axis: Any = None) -> np.ndarray:
    return np.sqrt(np.mean(e**2, axis=axis))


@register(
    kind=PluginKind.ANALYSIS,
    key="forecasting",
    name="Forecasting lab: daily series",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Compares forecasters (persistence, ridge, boosted trees, MLP, LSTM, GRU, Transformer) on daily series.",
    description=(
        "Rolling-origin evaluation by calendar year: every model is trained only on the past and tested on the same "
        "windows. RMSE and MAE per day ahead, skill against persistence, paired Wilcoxon tests (Holm) against a "
        "reference model over site-years, a Friedman test, training time, prediction time and model size."
    ),
    params=ForecastParams,
    layers=["fog", "cloud"],
    inputs=["A registered table with a date column, a target column and optional input and group columns"],
    outputs=["Leaderboard with CIs", "Error by day ahead", "Tests against the reference model", "Example forecasts"],
    references=[
        "Tashman, Out-of-sample tests of forecasting accuracy: an analysis and review, Int. J. Forecasting 16 (2000).",
        "Hyndman & Athanasopoulos, Forecasting: Principles and Practice, 3rd ed., OTexts (2021).",
        "Demšar, Statistical comparisons of classifiers over multiple data sets, JMLR 7 (2006) 1-30.",
    ],
    phase=7,
    tags=["forecasting", "analysis"],
)
class ForecastingLab:
    def __init__(self, params: ForecastParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t_start = time.perf_counter()
        p = self.p
        if not p.date_column or not p.target:
            raise ValueError("Choose the date column and the column to forecast")
        progress(0.01, "Reading the dataset")
        table, digest = load_source(p.source)
        ss = load_series(table, p.date_column, p.target, p.inputs, p.group_column)
        w = make_windows(ss, p.lookback, p.horizon)
        folds = year_folds(w, p.horizon, p.test_years, p.min_train_years)
        keys = p.models or default_models()
        reg = get_registry()
        ids = {k: model_id(k) for k in keys}
        names = {k: reg.get(ids[k]).name for k in keys}
        groups = [s.group for s in ss.series]

        units: list[str] = []
        unit_rmse: dict[str, list[float]] = {k: [] for k in keys}
        unit_mae: dict[str, list[float]] = {k: [] for k in keys}
        unit_h: dict[str, list[np.ndarray]] = {k: [] for k in keys}
        fit_s: dict[str, list[float]] = {k: [] for k in keys}
        pred_ms: dict[str, list[float]] = {k: [] for k in keys}
        size: dict[str, int] = {}
        params_n: dict[str, int | None] = {}
        info: dict[str, list[dict[str, Any]]] = {k: [] for k in keys}
        fold_rows = []
        example: dict[str, Any] | None = None
        steps = len(folds) * len(keys)
        done = 0
        for fold in folds:
            tr = np.flatnonzero(fold.train)
            te = np.flatnonzero(fold.test)
            if len(tr) < 50 or len(te) == 0:
                raise ValueError(
                    f"Too few windows for test year {fold.year} ({len(tr)} for training, {len(te)} for testing)"
                )
            order = tr[np.argsort(w.origin[tr], kind="stable")]
            n_val = max(1, int(round(p.validation_share * len(order))))
            fit_idx, val_idx = order[:-n_val], order[-n_val:]
            sc = Scaler.fit(w.X[fit_idx])
            Xf, Df = sc.x(w.X[fit_idx]), sc.delta(w.X[fit_idx], w.Y[fit_idx])
            Xv, Dv = sc.x(w.X[val_idx]), sc.delta(w.X[val_idx], w.Y[val_idx])
            Xt = sc.x(w.X[te])
            fold_groups = sorted(set(w.group[te].tolist()))
            fold_units = [f"{groups[g]} {fold.year}" for g in fold_groups]
            units.extend(fold_units)
            fold_rows.append(
                {
                    "year": fold.year,
                    "train_windows": int(len(fit_idx)),
                    "validation_windows": int(len(val_idx)),
                    "test_windows": int(len(te)),
                    "train_until": str(w.origin[fit_idx].max() + p.horizon),
                }
            )
            preds_fold: dict[str, np.ndarray] = {}
            for k in keys:
                progress(0.02 + 0.95 * done / steps, f"Test year {fold.year}: training {names[k]}")
                model = reg.create(ids[k], p.model_params.get(k) or {})
                t0 = time.perf_counter()
                model.fit(Xf, Df, Xv, Dv, p.seed)
                fit_s[k].append(time.perf_counter() - t0)
                t0 = time.perf_counter()
                Dhat = np.asarray(model.predict(Xt), dtype=float).reshape(len(te), p.horizon)
                pred_ms[k].append((time.perf_counter() - t0) / len(te) * 1e6)  # ms per 1000 windows
                Yhat = sc.back(w.X[te], Dhat)
                preds_fold[k] = Yhat
                err = Yhat - w.Y[te]
                for g in fold_groups:
                    m = w.group[te] == g
                    unit_rmse[k].append(float(_rmse(err[m])))
                    unit_mae[k].append(float(np.mean(np.abs(err[m]))))
                    unit_h[k].append(_rmse(err[m], axis=0))
                size[k] = model.size_bytes()
                params_n[k] = model.parameters()
                if model.info():
                    info[k].append({"year": fold.year, **model.info()})
                done += 1
            if fold is folds[-1]:
                example = self._example(w, te, preds_fold, groups, keys)

        tests_ref, ranks = self._tests(keys, unit_rmse, p.reference)
        persist = unit_rmse.get("persistence")
        table_rows = {}
        for k in keys:
            row: dict[str, Any] = {
                "rmse": summarize(unit_rmse[k]),
                "mae": summarize(unit_mae[k]),
                "rmse_by_day": [float(x) for x in np.mean(unit_h[k], axis=0)],
                "fit_s": summarize(fit_s[k]),
                "predict_ms_per_1000": summarize(pred_ms[k]),
                "size_bytes": size[k],
                "parameters": params_n[k],
            }
            if persist is not None:
                row["skill"] = summarize(
                    [1 - a / b if b > 0 else 0.0 for a, b in zip(unit_rmse[k], persist, strict=True)]
                )
            if info[k]:
                row["training"] = info[k]
            table_rows[k] = row
        reference = tests_ref["reference"]
        meta = dataset_info(p.source, digest, table) if p.source else {}
        result = {
            "kind": "forecasting",
            "title": f"Forecasting lab: {p.target}, {p.horizon} day(s) ahead",
            "data_origin": p.source.origin if p.source else "real",
            "dataset": meta,
            "params": p.model_dump(mode="json", exclude={"source"}),
            "series": {
                "groups": groups,
                "target": p.target,
                "inputs": p.inputs,
                "features": ss.feature_names,
                "windows": int(len(w)),
                "first_day": str(w.origin.min() - (p.lookback - 1)),
                "last_day": str(w.origin.max() + p.horizon),
                "years": sorted(set(year_of(w.origin).tolist())),
            },
            "folds": fold_rows,
            "models": keys,
            "names": names,
            "units": units,
            "values": {k: {"rmse": unit_rmse[k], "mae": unit_mae[k]} for k in keys},
            "table": table_rows,
            "reference": reference,
            "tests": tests_ref,
            "ranks": ranks,
            "example": example,
            "notes": ss.notes + _notes(p),
            "provenance": _provenance(digest),
        }
        result["runtime_s"] = time.perf_counter() - t_start
        progress(1.0, "Done")
        return result

    @staticmethod
    def _tests(keys: list[str], unit_rmse: dict[str, list[float]], reference: str | None) -> tuple[dict, dict]:
        ref = reference or min(keys, key=lambda k: float(np.mean(unit_rmse[k])))
        if len(keys) < 2:
            return {"reference": ref, "higher_is_better": False, "n": len(unit_rmse[ref]), "rows": []}, {}
        return compare_to_reference(unit_rmse, ref, higher_is_better=False), compare(unit_rmse, higher_is_better=False)

    @staticmethod
    def _example(w, te, preds, groups, keys) -> dict[str, Any]:
        """The last test year of the first group: actual values and the 1-day and H-day-ahead forecasts."""
        g = int(w.group[te][0])
        m = w.group[te] == g
        idx = np.flatnonzero(m)
        H = w.Y.shape[1]
        step = max(1, len(idx) // 370)
        idx = idx[::step]
        origin = w.origin[te][idx]
        return {
            "group": groups[g],
            "horizon": H,
            "dates": [str(o + 1) for o in origin],
            "actual": [float(v) for v in w.Y[te][idx, 0]],
            "actual_last": [float(v) for v in w.Y[te][idx, H - 1]],
            "dates_last": [str(o + H) for o in origin],
            "first_day": {k: [float(v) for v in preds[k][idx, 0]] for k in keys},
            "last_day": {k: [float(v) for v in preds[k][idx, H - 1]] for k in keys},
        }


def _notes(p: ForecastParams) -> list[str]:
    notes = [
        "Each test year is forecast by models trained only on windows that end before it; the latest "
        f"{p.validation_share:.0%} of those are held back for early stopping (all models train on the same rows).",
        "Models forecast the change from the last observed value; persistence (no change) is the baseline every "
        "model must beat. Skill = 1 - RMSE / RMSE of persistence on the same site-year.",
        "Inputs are only past values: future weather is not given to the models, as it would not be known when "
        "forecasting.",
        "Statistics are over site-years (one group in one test year). Wilcoxon tests need at least 6 of them to "
        "reach significance after correction.",
    ]
    if not deep.TORCH:
        notes.append(deep.INSTALL + " The LSTM, GRU and Transformer were not available for this run.")
    return notes


def _provenance(digest: str) -> dict[str, Any]:
    import sklearn

    out = {
        "smartagri_core": __version__,
        "numpy": np.__version__,
        "scikit_learn": sklearn.__version__,
        "dataset_sha256": digest,
    }
    if deep.TORCH:
        import torch

        out["torch"] = torch.__version__
    return out
