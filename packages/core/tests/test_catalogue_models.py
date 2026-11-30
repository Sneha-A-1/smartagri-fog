"""Phase 7f: XGBoost, LightGBM and the autoencoder anomaly detector."""

from __future__ import annotations

import pickle

import numpy as np
import pytest
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from smartagri_core import get_registry
from smartagri_core.edge.compress import variants
from smartagri_core.ml.models import build_estimator
from smartagri_core.status import CapabilityStatus

LIBS = ["xgboost", "lightgbm"]


def _classes(n: int = 300, k: int = 3, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    g = np.arange(n) % k
    X = rng.normal(size=(n, 4)) + np.eye(k, 4)[g] * 3
    return X, np.array([f"crop {c}" for c in g])


@pytest.mark.parametrize("lib", LIBS)
def test_boosted_classifier_text_labels_seeded_and_accurate(lib: str) -> None:
    X, y = _classes()
    m1 = build_estimator("classifier", lib, {"n_estimators": 50}, seed=3).fit(X, y)
    m2 = build_estimator("classifier", lib, {"n_estimators": 50}, seed=3).fit(X, y)
    assert list(m1.classes_) == ["crop 0", "crop 1", "crop 2"]
    assert np.array_equal(m1.predict_proba(X), m2.predict_proba(X))  # same seed, same model
    assert (m1.predict(X) == y).mean() > 0.9
    p = m1.predict_proba(X[:7])
    assert p.shape == (7, 3) and np.allclose(p.sum(axis=1), 1)
    # binary targets use the two-class objective and still return one column per class
    yb = np.where(y == "crop 0", "yes", "no")
    mb = build_estimator("classifier", lib, {"n_estimators": 30}, seed=3).fit(X, yb)
    assert mb.predict_proba(X).shape == (len(X), 2) and (mb.predict(X) == yb).mean() > 0.9


@pytest.mark.parametrize("lib", LIBS)
def test_boosted_subsampling_follows_the_seed(lib: str) -> None:
    X, y = _classes()
    params = {"n_estimators": 30, "subsample": 0.6, "colsample_bytree": 0.5}
    a = build_estimator("classifier", lib, params, seed=1).fit(X, y).predict_proba(X)
    b = build_estimator("classifier", lib, params, seed=1).fit(X, y).predict_proba(X)
    c = build_estimator("classifier", lib, params, seed=2).fit(X, y).predict_proba(X)
    assert np.array_equal(a, b) and not np.array_equal(a, c)


@pytest.mark.parametrize("lib", LIBS)
def test_boosted_regressor_and_fewer_rounds_versions(lib: str) -> None:
    rng = np.random.default_rng(0)
    X = rng.normal(size=(400, 3))
    y = 3 * X[:, 0] - 2 * X[:, 1] + rng.normal(0, 0.1, 400)
    pipe = Pipeline([("prep", StandardScaler()), ("model", build_estimator("regressor", lib, {}, seed=0))]).fit(X, y)
    assert np.corrcoef(pipe.predict(X), y)[0, 1] > 0.95
    vs = variants(pipe, X, y, seed=0)
    assert [v.key for v in vs] == ["full", "rounds_100", "rounds_50", "rounds_20"]
    sizes = [v.size_bytes for v in vs]
    assert sizes == sorted(sizes, reverse=True)  # cut boosters are genuinely smaller
    small = vs[-1].predict(X)
    assert not np.allclose(small, vs[0].predict(X))
    # the cut model survives pickling (it is what would be shipped to the device)
    model = pickle.loads(pickle.dumps(pipe.steps[-1][1].with_rounds(20)))
    assert model.rounds_ == 20 and np.allclose(model.predict(pipe[:-1].transform(X)), small)


def test_catalogue_entries_are_now_implemented() -> None:
    reg = get_registry()
    reg.ensure_loaded()
    for kind in ("classifier", "regressor"):
        for lib in LIBS:
            assert reg.get(f"{kind}:{lib}").status is CapabilityStatus.IMPLEMENTED
    assert reg.get("anomaly_detector:autoencoder").status is CapabilityStatus.IMPLEMENTED
    ids = {s.id for s in reg.all()}
    assert "anomaly_detector:autoencoder_anomaly" not in ids  # the old planned entry is gone, not duplicated


def test_autoencoder_finds_rows_off_the_learned_pattern() -> None:
    rng = np.random.default_rng(0)
    t = rng.normal(size=(500, 1))
    X = np.hstack([t, 2 * t, -t]) + rng.normal(0, 0.05, (500, 3))  # normal rows lie on a line
    a = rng.uniform(0.8, 1.5, (10, 1)) * rng.choice([-1, 1], (10, 1))
    X[:10] = np.hstack([a, -2 * a, a]) * 0.8  # anomalies break the pattern but stay within the value range
    det = get_registry().create("anomaly_detector:autoencoder", {})
    s1, f1 = det.detect(X, seed=4, contamination=0.02)
    s2, f2 = det.detect(X, seed=4, contamination=0.02)
    assert np.array_equal(s1, s2) and np.array_equal(f1, f2)  # seeded
    assert f1.sum() == 10  # the requested share is flagged
    assert roc_auc_score(np.r_[np.ones(10), np.zeros(490)], s1) > 0.95
    _, own_rule = det.detect(X, seed=4, contamination=None)  # robust z-score of the error
    assert own_rule[:10].sum() >= 5 and own_rule[10:].mean() < 0.05
