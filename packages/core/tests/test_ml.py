"""Phase 6a: ML lab and data processing lab."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from smartagri_core import get_registry
from smartagri_core.data.tables import read_table
from smartagri_core.ml.data import DatasetSource, TabularPreprocessor, build_frame, label_text, load_source
from smartagri_core.ml.lab import MlLabParams, decide_task, train_final
from smartagri_core.ml.processing import parse_truth
from smartagri_core.ml.samples import COLUMNS, crop_suitability
from smartagri_core.ml.unsupervised import fuzzy_cmeans
from smartagri_core.reports import build_report, export
from smartagri_core.stats import corrected_ttest, cv_summary, summarize


def _write(path: Path, header: list[str], rows: list[list[object]]) -> dict:
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    return {"path": str(path), "origin": "synthetic", "name": path.stem}


@pytest.fixture
def blobs(tmp_path: Path) -> dict:
    """Three well-separated groups in two number columns, a noise column, a category and a few missing values."""
    rng = np.random.default_rng(0)
    rows = []
    for i in range(150):
        g = i % 3
        cx, cy = [(0, 0), (6, 0), (0, 6)][g]
        x = round(float(rng.normal(cx, 0.6)), 3)
        y = round(float(rng.normal(cy, 0.6)), 3)
        rows.append(
            [
                f"r{i}",
                x if i % 37 else "",
                y,
                round(float(rng.normal()), 3),
                "ab"[i % 2],
                f"g{g}",
                2 * x + y if x != "" else 1.0,
            ]
        )
    return _write(tmp_path / "blobs.csv", ["id", "x", "y", "noise", "kind", "group", "value"], rows)


@pytest.fixture
def sample(tmp_path: Path) -> dict:
    return _write(tmp_path / "crops.csv", COLUMNS, crop_suitability(300, seed=11))


def run(plugin: str, params: dict) -> dict:
    r = get_registry().create(plugin, params).run()
    return json.loads(json.dumps(r))


def strip_times(r: dict) -> dict:
    r = dict(r)
    for k in ("runtime_s", "timing"):
        r.pop(k, None)
    return r


# --- statistics ------------------------------------------------------------------------------------------


def test_corrected_cv_statistics() -> None:
    a = [0.80, 0.82, 0.79, 0.81, 0.83, 0.80, 0.82, 0.81, 0.80, 0.84]
    assert corrected_ttest(a, a, 0.25) == (0.0, 1.0)
    diff, p = corrected_ttest([x + 0.01 for x in a], a, 0.25)
    assert diff == pytest.approx(0.01) and p == 0.0  # constant difference: no variance
    noisy = [x + d for x, d in zip(a, [0.03, -0.02, 0.01, 0.0, 0.02, -0.01, 0.03, 0.01, -0.02, 0.02], strict=True)]
    _, p_corr = corrected_ttest(noisy, a, 0.25)
    _, p_naive = corrected_ttest(noisy, a, 0.0)
    assert p_corr > p_naive  # the correction is more conservative
    assert cv_summary(a, 0.25)["half_width"] > summarize(a)["half_width"]


# --- data preparation ------------------------------------------------------------------------------------


def test_frame_types_columns_and_leaves_out_identifiers(blobs: dict) -> None:
    table, digest = load_source(DatasetSource(**blobs))
    assert len(digest) == 64
    frame = build_frame(table, [], exclude=("group",))
    assert [frame.columns[i] for i in frame.numeric] == ["x", "y", "noise", "value"]
    assert [frame.columns[i] for i in frame.categorical] == ["kind"]
    assert "id" in frame.excluded and "group" not in frame.columns
    assert frame.describe()["missing_values"] == 5
    with pytest.raises(ValueError, match="Unknown columns"):
        build_frame(table, ["nope"])
    assert (
        label_text(1.0) == "1"
        and label_text("2") == "2"
        and label_text(" maize ") == "maize"
        and label_text(True) == "True"
    )


def test_preprocessor_learns_only_from_the_rows_it_is_fitted_on() -> None:
    X = np.array([[1.0, "a"], [3.0, "b"], [np.nan, "a"], [100.0, None]], dtype=object)
    prep = TabularPreprocessor((0,), (1,), "mean", "standard", ("v", "c")).fit(X[:3])
    assert prep.imputer_.statistics_[0] == pytest.approx(2.0)  # the 4th row (100) is not seen
    out = prep.transform(X)
    assert out.shape == (4, 3)  # one scaled number + two categories ('(missing)' unseen -> all zeros)
    assert list(out[3, 1:]) == [0.0, 0.0]
    assert list(prep.get_feature_names_out()) == ["v", "c=a", "c=b"]


def test_task_detection(sample: dict) -> None:
    table = read_table(Path(sample["path"]).read_bytes(), "crops.csv")
    assert decide_task(table, "crop", "auto") == "classification"
    assert decide_task(table, "sensor_fault", "auto") == "classification"
    assert decide_task(table, "yield_t_ha", "auto") == "regression"
    assert decide_task(table, "yield_t_ha", "classification") == "classification"


# --- ML lab ------------------------------------------------------------------------------------------------

FAST = {"folds": 3, "repeats": 2, "model_params": {"random_forest": {"n_estimators": 25}}}


def test_ml_lab_classification_is_reproducible_and_beats_the_baseline(blobs: dict) -> None:
    params = {"source": blobs, "target": "group", "models": ["majority", "random_forest", "knn"], **FAST}
    a = run("analysis:ml_lab", params)
    b = run("analysis:ml_lab", params)
    assert strip_times(a) == strip_times(b)
    assert a["task"] == "classification" and a["classes"] == ["g0", "g1", "g2"] and a["cv"]["splits"] == 6
    assert a["table"]["random_forest"]["accuracy"]["mean"] > 0.95
    assert a["table"]["majority"]["accuracy"]["mean"] < 0.4
    assert a["reference"] in ("random_forest", "knn")
    base = next(t for t in a["tests"]["f1_macro"]["rows"] if t["other"] == "majority")
    assert base["outcome"] == "better"
    assert sum(sum(row) for row in a["confusion"]["random_forest"]) == 150  # each row once (first repetition)
    assert {f["name"] for f in a["importance"]["features"]} == {"x", "y", "noise", "value", "kind"}
    assert a["importance"]["features"][-1]["name"] in ("noise", "kind")


def test_ml_lab_regression_and_rare_classes(blobs: dict, tmp_path: Path) -> None:
    r = run(
        "analysis:ml_lab",
        {"source": blobs, "target": "value", "models": ["mean", "ridge"], "importance": False, **FAST},
    )
    assert r["task"] == "regression" and r["table"]["ridge"]["r2"]["mean"] > 0.9
    assert r["table"]["mean"]["r2"]["mean"] < 0.05 and len(r["points"]["actual"]) == 150
    p2 = {"source": blobs, "target": "value", "models": ["ridge"], "importance": False, **FAST, "seed": 2}
    assert run("analysis:ml_lab", p2)["scores"]["ridge"]["rmse"] != r["scores"]["ridge"]["rmse"]  # other folds
    rows = [[float(i), "a" if i < 30 else "b" if i < 58 else "c"] for i in range(60)]
    src = _write(tmp_path / "rare.csv", ["v", "label"], rows)
    r = run("analysis:ml_lab", {"source": src, "target": "label", "models": ["majority"], "importance": False, **FAST})
    assert r["classes"] == ["a", "b"] and any("fewer than 3 rows" in n for n in r["notes"])


def test_ml_lab_validation(blobs: dict) -> None:
    with pytest.raises(ValidationError, match="Unknown or unavailable model"):
        MlLabParams(source=blobs, target="group", models=["no_such_model"])
    with pytest.raises(ValidationError, match="reference model"):
        MlLabParams(source=blobs, target="group", models=["knn"], reference="svm")
    with pytest.raises(ValueError, match="(?i)not available as a regressor"):
        run("analysis:ml_lab", {"source": blobs, "target": "value", "models": ["naive_bayes"]})
    with pytest.raises(ValueError, match="target"):
        run("analysis:ml_lab", {"source": blobs})
    changed = blobs | {"sha256": "0" * 64}
    with pytest.raises(ValueError, match="changed"):
        run("analysis:ml_lab", {"source": changed, "target": "group"})


def test_saved_model_retrains_identically_and_predicts(blobs: dict) -> None:
    p = MlLabParams(source=blobs, target="group", **FAST)
    m1, m2 = train_final(p, "random_forest"), train_final(p, "random_forest")
    rows = [{"x": 6.1, "y": 0.2, "noise": 0, "kind": "a", "value": 12}, {"x": 0.1, "y": 5.8, "kind": "zzz"}]
    a, b = m1.predict(rows), m2.predict(rows)
    assert a == b
    assert [x["prediction"] for x in a["predictions"]] == ["g1", "g2"]
    assert a["predictions"][0]["confidence"] > 0.8
    assert any("zzz" in w for w in a["warnings"])
    assert m1.rows == 150 and m1.columns == ["x", "y", "noise", "kind", "value"]


# --- data processing lab -----------------------------------------------------------------------------------


def test_pca_and_quality(blobs: dict) -> None:
    r = run(
        "analysis:dimensionality_reduction", {"source": blobs, "features": ["x", "y", "noise"], "color_by": "group"}
    )
    assert sum(r["explained"]) == pytest.approx(1.0) and r["cumulative"][-1] == pytest.approx(1.0)
    assert r["components_needed"]["80"] <= r["components_needed"]["95"] <= 3
    assert len(r["points"]["xy"]) == 150 and set(r["points"]["color"]["values"]) == {"g0", "g1", "g2"}
    q = {c["name"]: c for c in r["quality"]}
    assert q["x"]["missing"] == 5 and q["y"]["missing"] == 0
    assert r["correlation"]["columns"] == ["x", "y", "noise"]


def test_clustering_finds_the_three_groups(blobs: dict) -> None:
    params = {"source": blobs, "features": ["x", "y"], "k_values": [2, 3, 4], "runs": 4, "compare_with": "group"}
    r = run("analysis:clustering", params)
    assert strip_times(r) == strip_times(run("analysis:clustering", params))
    for alg in ("kmeans", "hierarchical", "fuzzy_cmeans"):
        assert r["best"][alg]["k"] == 3
        best = next(s for s in r["settings"] if s["algorithm"] == alg and s["k"] == 3)
        assert best["summary"]["ari"]["mean"] > 0.95 and best["stability"]["mean"] > 0.95
    db = next(s for s in r["settings"] if s["algorithm"] == "dbscan")
    assert db["summary"]["clusters"]["mean"] == pytest.approx(3, abs=1)
    assert r["tests"]["silhouette"]["n"] == 4
    assert sum(p["size"] for p in r["final"]["kmeans"]["profiles"]) == 150


def test_fuzzy_cmeans_memberships() -> None:
    X = np.vstack([np.random.default_rng(1).normal(c, 0.2, size=(30, 2)) for c in (0.0, 5.0)])
    centres, u, _ = fuzzy_cmeans(X, 2, 2.0, seed=3)
    assert np.allclose(u.sum(axis=1), 1.0)
    assert sorted(np.round(centres[:, 0]).tolist()) == [0.0, 5.0]
    _, u2, _ = fuzzy_cmeans(X, 2, 2.0, seed=3)
    assert np.array_equal(u, u2)


def test_anomaly_detection_with_known_faults(sample: dict) -> None:
    params = {
        "source": sample,
        "features": ["temperature_c", "soil_moisture_pct", "humidity_pct"],
        "label_column": "sensor_fault",
        "runs": 3,
    }
    r = run("analysis:anomaly_detection", params)
    assert strip_times(r) == strip_times(run("analysis:anomaly_detection", params))
    assert r["labelled"] and r["known_anomalies"] > 0
    assert all(r["table"][d]["flagged_share"]["mean"] == pytest.approx(0.05, abs=0.01) for d in r["names"])
    assert max(r["table"][d]["roc_auc"]["mean"] for d in r["names"]) > 0.85
    assert len(r["top"]) == 25 and r["top"][0]["score"] >= r["top"][-1]["score"]
    assert np.allclose(np.diag(r["agreement"]), 1.0)
    unlabelled = run(
        "analysis:anomaly_detection", params | {"label_column": None, "detectors": ["robust_zscore", "lof"]}
    )
    assert set(unlabelled["metrics"]) == {"flagged_share", "stability"}


def test_truth_labels() -> None:
    assert parse_truth(["1", 0, "Fault", "normal", None, "yes"]).tolist() == [1, 0, 1, 0, -1, 1]
    with pytest.raises(ValueError, match="found: maybe"):
        parse_truth(["1", "maybe"])


def test_sample_dataset_is_seeded() -> None:
    assert crop_suitability(50, seed=4) == crop_suitability(50, seed=4)
    assert crop_suitability(50, seed=4) != crop_suitability(50, seed=5)
    assert len(crop_suitability(10)[0]) == len(COLUMNS)


def test_reports_for_every_new_kind(blobs: dict, sample: dict) -> None:
    results = [
        run("analysis:ml_lab", {"source": blobs, "target": "group", "models": ["majority", "knn"], **FAST}),
        run("analysis:ml_lab", {"source": blobs, "target": "value", "models": ["mean", "ridge"], **FAST}),
        run("analysis:dimensionality_reduction", {"source": blobs, "color_by": "group"}),
        run("analysis:clustering", {"source": blobs, "features": ["x", "y"], "k_values": [2, 3], "runs": 2}),
        run("analysis:anomaly_detection", {"source": sample, "label_column": "sensor_fault", "runs": 2}),
    ]
    for r in results:
        report = build_report(r)
        assert report.kind == r["kind"] and report.tables and report.figures
        assert any("declared synthetic" in c for c in report.caveats)
        data, _, name = export(r, "xlsx")
        assert name.endswith(".xlsx") and len(data) > 1000
