"""Phase 7d part 2: edge profiling and compression."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from sklearn.datasets import make_classification, make_regression
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.neighbors import KNeighborsClassifier
from sklearn.neural_network import MLPClassifier, MLPRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from smartagri_core import get_registry
from smartagri_core.edge.compress import _quantise, variants
from smartagri_core.edge.host import calibrate, host_info
from smartagri_core.edge.profile import DeviceBudget, _fits

SAMPLES = Path(__file__).resolve().parents[3] / "docs" / "data" / "samples"


def _pipe(est, X, y) -> Pipeline:
    return Pipeline([("prep", StandardScaler()), ("model", est)]).fit(X, y)


@pytest.fixture(scope="module")
def cls_data():
    return make_classification(n_samples=400, n_features=8, n_informative=5, n_classes=3, random_state=0)


@pytest.mark.parametrize(
    "est",
    [LogisticRegression(max_iter=500), MLPClassifier(hidden_layer_sizes=(16,), max_iter=400, random_state=0)],
    ids=["logistic", "mlp"],
)
def test_weights_float64_reproduce_the_model_exactly(cls_data, est) -> None:
    X, y = cls_data
    pipe = _pipe(est, X, y)
    vs = {v.key: v for v in variants(pipe, X, y, 1)}
    assert list(vs) == ["full", "weights_float64", "weights_float32", "weights_float16", "weights_int8"]
    assert np.array_equal(vs["weights_float64"].predict(X), pipe.predict(X))  # our forward pass is the model's
    assert (vs["weights_float32"].predict(X) == pipe.predict(X)).mean() > 0.99
    sizes = [vs[k].size_bytes for k in ("weights_float64", "weights_float32", "weights_float16", "weights_int8")]
    assert sizes == sorted(sizes, reverse=True)
    assert vs["full"].parameters == vs["weights_int8"].parameters > 0


def test_binary_and_regression_forward_passes() -> None:
    Xb, yb = make_classification(n_samples=300, n_features=6, random_state=1)
    for est in (LogisticRegression(), MLPClassifier(hidden_layer_sizes=(8,), max_iter=500, random_state=0)):
        pipe = _pipe(est, Xb, yb)
        assert np.array_equal(variants(pipe, Xb, yb, 1)[1].predict(Xb), pipe.predict(Xb))
    Xr, yr = make_regression(n_samples=300, n_features=6, noise=1.0, random_state=1)
    for est in (Ridge(), MLPRegressor(hidden_layer_sizes=(8,), max_iter=800, random_state=0)):
        pipe = _pipe(est, Xr, yr)
        assert np.allclose(variants(pipe, Xr, yr, 1)[1].predict(Xr), pipe.predict(Xr))


def test_int8_error_is_at_most_half_a_step() -> None:
    w = np.random.default_rng(0).normal(size=(5, 40))
    deq, nbytes = _quantise(w, "int8", axis=1)
    step = np.abs(w).max(axis=1, keepdims=True) / 127
    assert np.all(np.abs(deq - w) <= step / 2 + 1e-12)
    assert nbytes == w.size + 5 * 4  # one byte per weight and one float32 scale per output row


def test_fewer_trees_and_fewer_points(cls_data) -> None:
    X, y = cls_data
    pipe = _pipe(RandomForestClassifier(n_estimators=40, random_state=0), X, y)
    vs = variants(pipe, X, y, 1)
    assert [v.key for v in vs] == ["full", "trees_20", "trees_10", "trees_4"]
    forest = pipe.steps[-1][1]
    Xt = pipe[:-1].transform(X)
    manual = np.mean([t.predict_proba(Xt) for t in forest.estimators_[:10]], axis=0)
    assert np.array_equal(vs[2].predict(X), forest.classes_[manual.argmax(axis=1)])
    assert [v.size_bytes for v in vs] == sorted((v.size_bytes for v in vs), reverse=True)
    assert len(forest.estimators_) == 40  # the full model is untouched

    knn = _pipe(KNeighborsClassifier(5), X, y)
    kv = variants(knn, X, y, 1)
    kept = kv[2].predict.__self__.steps[-1][1]._fit_X.shape[0]  # 25%
    assert kept == sum(round(0.25 * (y == c).sum()) for c in np.unique(y))
    assert variants(knn, X, y, 1)[1].size_bytes == kv[1].size_bytes  # seeded: the same subset


def test_device_check() -> None:
    v = {"latency": {"median_us": 1500.0, "p95_us": 2000.0}, "size_bytes": 3 * 2**20, "peak_kb": 1024.0}
    ok = _fits(v, DeviceBudget(latency_ms=2, storage_mb=4, ram_mb=8))
    assert ok["fits"] and ok["memory_mb"] == pytest.approx(4.0)
    slow = _fits(v, DeviceBudget(latency_ms=2, slowdown=3, slowdown_source="assumed"))
    assert slow["latency_ms"] == pytest.approx(4.5) and slow["latency"] is False and slow["fits"] is False
    assert _fits(v, DeviceBudget(storage_mb=2))["storage"] is False
    with pytest.raises(ValidationError, match="measured on the device or assumed"):
        DeviceBudget(slowdown=3)


def test_host_and_calibration() -> None:
    h = host_info()
    assert h["logical_cpus"] and h["python"] and h["scikit_learn"]
    c = calibrate(repeats=2)
    assert all(c[k] > 0 for k in ("numpy_matmul_ms", "python_loop_ms", "sklearn_predict_ms"))


def _tabular(**kw) -> dict:
    p = json.loads((SAMPLES / "ml-lab-crop.json").read_text())
    p["source"]["path"] = str(SAMPLES / "synthetic-crop-suitability.csv")
    return {
        **p,
        "models": ["logistic_regression", "random_forest"],
        "folds": 3,
        "repeats": 1,
        "rounds": 2,
        "calls": 10,
        "batch": 32,
        "model_params": {"random_forest": {"n_estimators": 20}},
        **kw,
    }


def test_profile_is_deterministic_apart_from_timings() -> None:
    reg = get_registry()
    p = _tabular(device={"name": "tiny", "latency_ms": 0.000001, "storage_mb": 100})
    r1, r2 = (reg.create("analysis:edge_profile", p).run() for _ in range(2))
    assert r1["kind"] == "analysis.edge_profile" and r1["data_origin"] == "synthetic"

    def stable(r: dict) -> list:
        return [
            [(v["key"], v["metric"], v["size_bytes"], v.get("vs_full")) for v in m["versions"]] for m in r["models"]
        ]

    assert json.dumps(stable(r1)) == json.dumps(stable(r2))
    lr, rf = r1["models"]
    assert [v["key"] for v in lr["versions"]][:2] == ["full", "weights_float64"]
    assert [v["key"] for v in rf["versions"]] == ["full", "trees_10", "trees_5", "trees_2"]
    assert all(v["size_ratio"] < 1 for v in rf["versions"][1:])
    assert all(v["device"]["fits"] is False for m in r1["models"] for v in m["versions"])  # impossible latency
    assert lr["preprocessing_latency"]["median_us"] > 0
    from smartagri_core.reports import build_report

    rep = build_report(r1)
    assert rep.tables[0].key == "versions" and len(rep.tables[0].rows) == 9


def test_image_pipeline_profile() -> None:
    p = {
        "images": {"path": str(SAMPLES / "synthetic-leaves.zip"), "origin": "synthetic", "name": "leaves"},
        "models": ["logistic_regression"],
        "folds": 3,
        "repeats": 1,
        "rounds": 2,
        "calls": 10,
        "batch": 16,
        "photos": 5,
        "compress": False,
    }
    r = get_registry().create("analysis:edge_profile_images", p).run()
    pl = r["pipeline"]
    assert pl["photos"] == 5 and pl["features"] == 58 and pl["per_photo"]["median_ms"] > 0
    assert pl["end_to_end_ms"]["logistic_regression"] > pl["per_photo"]["median_ms"]
    assert [v["key"] for v in r["models"][0]["versions"]] == ["full"]


def test_every_registered_model_builds_and_fits() -> None:
    """Guards against library changes such as scikit-learn 1.9 making ``loss`` the first argument of MLPRegressor."""
    import warnings

    from smartagri_core.ml.models import build_estimator
    from smartagri_core.registry import PluginKind

    reg = get_registry()
    reg.ensure_loaded()
    X, yc = make_classification(n_samples=120, n_features=5, random_state=0)
    _, yr = make_regression(n_samples=120, n_features=5, random_state=0)
    for kind, y in (("classifier", yc), ("regressor", yr)):
        specs = [s for s in reg.all(PluginKind(kind)) if s.runnable]
        assert specs
        for s in specs:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                est = build_estimator(kind, s.key, None, 1).fit(X, y)
            assert len(est.predict(X)) == len(y), s.key
