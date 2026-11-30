"""Phase 7f: forecasting lab, windows and folds, forecasters and the PyTorch sequence models."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from smartagri_core import get_registry
from smartagri_core.data.tables import read_table
from smartagri_core.ts import deep
from smartagri_core.ts.data import Scaler, load_series, make_windows, year_folds
from smartagri_core.ts.lab import ForecastParams, default_models


def _series_csv(path: Path, years: int = 4, gap: bool = False) -> dict:
    """Two sites; soil wetness responds to yesterday's rain and dries out, plus noise."""
    rng = np.random.default_rng(0)
    rows = []
    for site in ("north", "south"):
        s = 0.3
        d0 = date(2018, 1, 1)
        for k in range(365 * years):
            d = d0 + timedelta(days=k)
            rain = float(rng.exponential(4.0)) if rng.random() < 0.25 else 0.0
            temp = 25 + 8 * np.sin(2 * np.pi * k / 365) + rng.normal(0, 1)
            rows.append([d.isoformat(), site, round(s, 4), round(rain, 2), round(float(temp), 2)])
            s = float(np.clip(0.92 * s + 0.012 * rain - 0.002 * (temp - 25) + 0.02 + rng.normal(0, 0.005), 0, 1))
    if gap:
        del rows[100:110]  # ten missing days at the first site
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["day", "site", "wetness", "rain", "temp"])
        w.writerows(rows)
    return {"path": str(path), "origin": "synthetic", "name": path.stem}


def _run(params: dict) -> dict:
    reg = get_registry()
    return reg.create("analysis:forecasting", params).run()


def _strip(r: dict) -> dict:
    out = {k: v for k, v in r.items() if k not in ("runtime_s",)}
    out["table"] = {
        m: {k: v for k, v in row.items() if k not in ("fit_s", "predict_ms_per_1000")} for m, row in r["table"].items()
    }
    return out


def test_windows_skip_gaps_and_folds_do_not_leak(tmp_path: Path) -> None:
    src = _series_csv(tmp_path / "s.csv", gap=True)
    table = read_table(Path(src["path"]).read_bytes(), "s.csv")
    ss = load_series(table, "day", "wetness", ["rain", "temp"], "site")
    assert [s.group for s in ss.series] == ["north", "south"] and any("no target value" in n for n in ss.notes)
    w = make_windows(ss, lookback=14, horizon=3)
    assert w.X.shape[1:] == (14, 5) and w.Y.shape[1] == 3  # target, rain, temp, day-of-year sin and cos
    assert not np.isnan(w.X).any() and not np.isnan(w.Y).any()
    north = w.group == 0
    full = 365 * 4 - 14 - 3 + 1
    assert north.sum() == full - (10 + 14 + 3 - 1)  # every window touching the 10-day gap is dropped
    # the window's last input is the origin day's value, its first target the next day's
    o = w.origin[~north][5]
    k = int((o - np.datetime64("2018-01-01")).astype(int))
    assert w.X[~north][5, -1, 0] == pytest.approx(ss.series[1].target[k])
    assert w.Y[~north][5, 0] == pytest.approx(ss.series[1].target[k + 1])
    folds = year_folds(w, horizon=3, test_years=2, min_train_years=1)
    assert [f.year for f in folds] == [2020, 2021]
    for f in folds:
        assert (w.origin[f.train] + 3).max() < np.datetime64(f"{f.year}-01-01")
        assert (w.origin[f.test].astype("datetime64[Y]").astype(int) + 1970 == f.year).all()
    with pytest.raises(ValueError, match="year"):
        year_folds(w, horizon=3, test_years=4, min_train_years=1)


def test_scaler_round_trip_and_persistence_is_last_value() -> None:
    rng = np.random.default_rng(1)
    X = rng.normal(size=(50, 7, 3))
    Y = rng.normal(size=(50, 4))
    sc = Scaler.fit(X)
    assert np.allclose(sc.back(X, sc.delta(X, Y)), Y, atol=1e-5)
    pers = get_registry().create("forecaster:persistence").fit(sc.x(X), sc.delta(X, Y), None, None, 0)
    assert np.allclose(sc.back(X, pers.predict(sc.x(X))), np.repeat(X[:, -1:, 0], 4, axis=1))


def test_lab_beats_persistence_and_is_reproducible(tmp_path: Path) -> None:
    src = _series_csv(tmp_path / "s.csv")
    params = {
        "source": src,
        "date_column": "day",
        "target": "wetness",
        "inputs": ["rain", "temp"],
        "group_column": "site",
        "lookback": 14,
        "horizon": 3,
        "test_years": 2,
        "models": ["persistence", "ridge", "lightgbm"],
        "model_params": {"lightgbm": {"n_estimators": 30}},
    }
    r = _run(params)
    assert r["units"] == ["north 2020", "south 2020", "north 2021", "south 2021"]
    assert r["table"]["ridge"]["rmse"]["mean"] < r["table"]["persistence"]["rmse"]["mean"]
    assert r["table"]["ridge"]["skill"]["mean"] > 0.05
    assert r["table"]["persistence"]["skill"]["mean"] == 0
    errors = r["table"]["persistence"]["rmse_by_day"]
    assert errors == sorted(errors)  # persistence gets worse further ahead
    assert r["reference"] in ("ridge", "lightgbm")
    assert _strip(r) == _strip(_run(params))
    assert r["example"]["group"] == "north" and len(r["example"]["dates"]) == len(r["example"]["actual"])


def test_validation() -> None:
    with pytest.raises(ValidationError, match="Unknown forecasting model"):
        ForecastParams(models=["arima"])
    with pytest.raises(ValidationError, match="Unknown forecasting model"):
        ForecastParams(models=["cnn"])  # a deep model that is not a forecaster
    with pytest.raises(ValidationError, match="reference"):
        ForecastParams(models=["ridge"], reference="persistence")
    assert set(default_models()) >= {"persistence", "ridge", "lightgbm", "mlp"}
    assert ("lstm" in default_models()) is deep.TORCH


@pytest.mark.skipif(not deep.TORCH, reason="PyTorch not installed (uv sync --group deep)")
@pytest.mark.parametrize("key", ["lstm", "gru", "transformer"])
def test_sequence_models_are_seeded_and_learn(key: str) -> None:
    rng = np.random.default_rng(0)
    n, L = 600, 10
    X = rng.normal(size=(n, L, 3)).astype(np.float32)
    D = (0.8 * X[:, -1, 1:2] + 0.5 * X[:, -3, 2:3]).repeat(2, axis=1).astype(np.float32)  # learnable from the window
    params = {"epochs": 25, "patience": 25, "hidden": 16, "batch_size": 64, "learning_rate": 5e-3}
    if key == "transformer":
        params["heads"] = 2
    reg = get_registry()
    a = reg.create(f"deep_model:{key}", params).fit(X[:500], D[:500], X[500:], D[500:], seed=7)
    b = reg.create(f"deep_model:{key}", params).fit(X[:500], D[:500], X[500:], D[500:], seed=7)
    pa, pb = a.predict(X[500:]), b.predict(X[500:])
    assert np.array_equal(pa, pb)  # same seed, same model
    mse = float(np.mean((pa - D[500:]) ** 2))
    assert mse < 0.3 * float(np.mean(D[500:] ** 2))  # far better than predicting no change
    assert a.parameters() > 0 and a.size_bytes() > 0 and 1 <= a.info()["best_epoch"] <= 25
