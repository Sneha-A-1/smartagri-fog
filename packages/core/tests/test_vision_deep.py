"""Phase 7f: deep image models (CNN, ResNet-18, EfficientNet-B0) against hand-crafted measurements."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from smartagri_core import get_registry
from smartagri_core.vision import deep
from smartagri_core.vision.deep_lab import LeafDeepParams

LEAVES = Path(__file__).resolve().parents[3] / "docs" / "data" / "samples" / "synthetic-leaves.zip"
needs_torch = pytest.mark.skipif(not deep.TORCH, reason="PyTorch not installed (uv sync --group deep)")


def _params(**kw) -> dict:
    return {
        "images": {"path": str(LEAVES), "origin": "synthetic", "name": "synthetic leaves"},
        "folds": 2,
        "repeats": 1,
        "seed": 3,
        "max_per_class": 10,
        **kw,
    }


def test_validation() -> None:
    with pytest.raises(ValidationError, match="Unknown approach"):
        LeafDeepParams(**_params(approaches=["vgg"]))
    with pytest.raises(ValidationError, match="Unknown classifier"):
        LeafDeepParams(**_params(approaches=["measurements:nope"]))
    with pytest.raises(ValidationError, match="reference"):
        LeafDeepParams(**_params(approaches=["measurements:svm"], reference="cnn"))
    status = get_registry().get("deep_model:cnn").status.value
    assert status == ("implemented" if deep.TORCH else "needs-integration")
    assert get_registry().get("deep_model:yolo").status.value == "planned"


@needs_torch
def test_cnn_is_seeded() -> None:
    rng = np.random.default_rng(0)
    X = rng.integers(0, 255, size=(40, 32, 32, 3), dtype=np.uint8)
    y = np.arange(40) % 2
    X[y == 1, :16] = 255  # learnable: bright top half
    p = {"image_size": 32, "epochs": 4, "patience": 4, "width": 8}
    reg = get_registry()
    a = reg.create("deep_model:cnn", p).fit(X, y, None, 2, seed=5).predict_proba(X)
    b = reg.create("deep_model:cnn", p).fit(X, y, None, 2, seed=5).predict_proba(X)
    assert a.shape == (40, 2) and np.allclose(a.sum(axis=1), 1) and np.array_equal(a, b)


@needs_torch
def test_lab_compares_measurements_cnn_and_pretrained_networks() -> None:
    params = _params(
        approaches=["measurements:logistic_regression", "cnn", "resnet", "resnet_finetune"],
        approach_params={"cnn": {"epochs": 2, "image_size": 48}, "resnet_finetune": {"epochs": 1}},
    )
    reg = get_registry()
    r = reg.create("analysis:leaf_deep", params).run()
    assert r["kind"] == "vision.deep" and r["cv"]["scores"] == 2
    assert set(r["table"]) == set(params["approaches"]) and r["reference"] in r["approaches"]
    bb = r["backbones"]["resnet"]
    assert bb["weights_file"].startswith("resnet18-") and bb["parameters"] > 10_000_000 and bb["embedding"] == 512
    assert r["cost"]["resnet"]["backbone"] == "resnet" and r["cost"]["cnn"]["trained_parameters"] > 0
    assert r["cost"]["resnet"]["trained_parameters"] == 512 * len(r["classes"]) + len(r["classes"])
    # frozen embeddings + logistic regression are fully deterministic; the whole run repeats exactly
    again = reg.create("analysis:leaf_deep", params).run()
    assert again["values"] == r["values"]
