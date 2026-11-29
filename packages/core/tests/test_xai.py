"""Phase 7b: explainable AI."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pytest
from smartagri_core import get_registry
from smartagri_core.ml.lab import MlLabParams, train_final
from smartagri_core.reports import build_report
from smartagri_core.xai.shapley import grid_for, partial_dependence, shapley


def test_exact_shapley_of_a_linear_model_matches_the_closed_form() -> None:
    rng = np.random.default_rng(0)
    w = np.array([2.0, -1.0, 0.5, 0.0])
    bg = rng.normal(size=(40, 4))
    x = np.array([1.0, 2.0, -3.0, 5.0])
    r = shapley(lambda rows: rows.astype(float) @ w + 3.0, x, bg)
    assert r["method"] == "exact"
    assert np.allclose(r["phi"], w * (x - bg.mean(axis=0)))  # interventional Shapley of a linear model
    assert r["base"] + r["phi"].sum() == pytest.approx(r["fx"])
    assert r["phi"][3] == pytest.approx(0.0)  # an input the model ignores gets nothing


def test_sampling_agrees_with_exact_and_is_seeded() -> None:
    rng = np.random.default_rng(1)
    bg = rng.normal(size=(20, 12))
    x = rng.normal(size=12)

    def f(rows: np.ndarray) -> np.ndarray:
        r = rows.astype(float)
        return np.tanh(r[:, 0] * r[:, 1]) + r[:, 2] ** 2 - 0.5 * r[:, 5]

    a = shapley(f, x, bg, permutations=400, seed=3)
    b = shapley(f, x, bg, permutations=400, seed=3)
    assert a["method"].startswith("sampling") and np.array_equal(a["phi"], b["phi"])
    assert a["base"] + a["phi"].sum() == pytest.approx(a["fx"])  # still adds up exactly
    groups = [[0, 1], [2], [5], [3, 4, 6, 7, 8, 9, 10, 11]]
    exact = shapley(f, x, bg, groups)
    grouped = np.array([a["phi"][g].sum() for g in groups])
    assert np.allclose(grouped, exact["phi"], atol=4 * max(a["se"].max(), 0.02) * 3)
    assert abs(exact["phi"][3]) < 1e-9  # the ignored inputs, as one group


def test_partial_dependence() -> None:
    bg = np.column_stack([np.linspace(0, 1, 30), np.zeros(30)]).astype(object)
    pd = partial_dependence(lambda r: (2 * r[:, 0].astype(float)).reshape(-1, 1), bg, 0, [0.0, 0.5, 1.0])
    assert np.allclose(np.array(pd["mean"])[:, 0], [0.0, 1.0, 2.0]) and len(pd["ice"]) == 25
    assert grid_for(np.array(["b", "a", None, "b"], dtype=object), False) == ["a", "b"]
    assert len(grid_for(np.arange(100.0), True)) == 15


@pytest.fixture
def source(tmp_path: Path) -> dict:
    rng = np.random.default_rng(2)
    path = tmp_path / "d.csv"
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["x", "noise", "kind", "label", "value"])
        for i in range(150):
            x = float(rng.normal())
            w.writerow(
                [
                    round(x, 3),
                    round(float(rng.normal()), 3),
                    "ab"[i % 2],
                    "hi" if x > 0 else "lo",
                    round(3 * x + (i % 2), 3),
                ]
            )
    return {"path": str(path), "origin": "synthetic", "name": "d"}


def test_saved_model_explains_one_prediction(source: dict) -> None:
    tm = train_final(MlLabParams(source=source, target="label", features=["x", "noise", "kind"]), "logistic_regression")
    e = tm.explain({"x": 2.0, "noise": 0.1, "kind": "a"})
    assert e["class"] == "hi" and e["method"] == "exact" and abs(e["residual"]) < 1e-9
    assert e["contributions"][0]["feature"] == "x" and e["contributions"][0]["contribution"] > 0.2
    assert e["value"] == pytest.approx(
        tm.pipeline.predict_proba(tm.to_matrix([{"x": 2.0, "noise": 0.1, "kind": "a"}])[0])[0, 0]
    )
    lo = tm.explain({"x": 2.0, "noise": 0.1, "kind": "a"}, target_class="lo")
    assert lo["contributions"][0]["contribution"] < 0
    reg = train_final(MlLabParams(source=source, target="value", features=["x", "kind"]), "ridge")
    er = reg.explain({"x": 1.0, "kind": "b"})
    assert er["explained"] == "predicted value" and er["contributions"][0]["feature"] == "x"


def test_explain_model_analysis(source: dict) -> None:
    params = {
        "source": source,
        "target": "label",
        "features": ["x", "noise", "kind"],
        "model": "random_forest",
        "rows": 20,
    }
    params["model_params"] = {"random_forest": {"n_estimators": 30}}
    a = get_registry().create("analysis:explain_model", params).run()
    b = get_registry().create("analysis:explain_model", params).run()
    strip = lambda r: {k: v for k, v in json.loads(json.dumps(r)).items() if k != "runtime_s"}  # noqa: E731
    assert strip(a) == strip(b)
    assert a["features"][0]["name"] == "x" and a["residual"] < 1e-9 and len(a["features"][0]["points"]) == 20
    assert [p["feature"] for p in a["pdp"]][0] == "x" and len(a["pdp"][0]["mean"][0]) == 2  # two classes
    rep = build_report(json.loads(json.dumps(a)))
    assert rep.tables and rep.figures
