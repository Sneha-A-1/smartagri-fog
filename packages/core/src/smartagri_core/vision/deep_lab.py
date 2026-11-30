"""Deep image models against hand-crafted measurements on the same leaf photos, folds and tests.

Approaches:

- ``measurements:<classifier>``: the crop-health lab's 58 colour, lesion, texture and shape measurements with one of
  the ML lab's classifiers (the reference point from Phase 6b);
- ``cnn``: a small CNN trained from scratch in each fold;
- ``resnet`` / ``efficientnet``: frozen ImageNet networks as feature extractors, a logistic regression on top;
- ``resnet_finetune`` / ``efficientnet_finetune``: the same networks with their last stage trained in each fold.

Every approach is trained and tested on the same seeded folds as the crop-health lab (grouped by leaf when the
collection marks leaves), and scored with the same metrics and corrected resampled t-tests (Nadeau & Bengio 2003)
against a reference approach, Holm-corrected. Representations that do not depend on the labels (the measurements,
the frozen embeddings and the frozen stem outputs) are computed once for all photos; everything that learns from
labels is fitted inside each training fold only.
"""

from __future__ import annotations

import pickle
import time
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sklearn.base import clone
from sklearn.metrics import confusion_matrix

from smartagri_core import __version__
from smartagri_core.ml.lab import _exists, _pipeline, _scores, splits_for
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, get_registry, register
from smartagri_core.stats import compare_cv_to_reference, cv_summary
from smartagri_core.status import CapabilityStatus
from smartagri_core.vision import deep
from smartagri_core.vision.archive import ImageSource
from smartagri_core.vision.features import FEATURE_NAMES
from smartagri_core.vision.lab import CropHealthParams, prepare_images

DEEP = {
    "cnn": ("deep_model:cnn", {}),
    "resnet": ("deep_model:resnet", {"mode": "frozen"}),
    "resnet_finetune": ("deep_model:resnet", {"mode": "fine_tune"}),
    "efficientnet": ("deep_model:efficientnet", {"mode": "frozen"}),
    "efficientnet_finetune": ("deep_model:efficientnet", {"mode": "fine_tune"}),
}
DEFAULT_APPROACHES = ["measurements:hist_gradient_boosting", "measurements:svm", "cnn", "resnet", "efficientnet"]
METRICS = ["f1_macro", "accuracy", "balanced_accuracy", "roc_auc"]
NAMES = {
    "cnn": "CNN from scratch",
    "resnet": "ResNet-18, frozen + logistic regression",
    "resnet_finetune": "ResNet-18, last stage fine-tuned",
    "efficientnet": "EfficientNet-B0, frozen + logistic regression",
    "efficientnet_finetune": "EfficientNet-B0, last blocks fine-tuned",
}


class LeafDeepParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_dataset_id: str | None = Field(
        None, title="Leaf images", description="A registered collection of leaf photos."
    )
    images: ImageSource | None = Field(
        None, description="Filled in by the server from the collection. Set it yourself only from the command line."
    )
    approaches: list[str] = Field(default_factory=lambda: list(DEFAULT_APPROACHES), min_length=1, max_length=10)
    approach_params: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Parameters per approach, for example {'cnn': {'epochs': 30}}."
    )
    reference: str | None = Field(None, description="Approach the others are tested against. Empty: the best.")
    folds: int = Field(5, ge=2, le=20)
    repeats: int = Field(2, ge=1, le=10, description="Deep models are slow on a CPU; 5 folds x 2 repeats by default.")
    seed: int = Field(1, ge=0)
    max_per_class: int | None = Field(
        None, ge=10, le=5000, description="Use at most this many seeded photos per class."
    )

    @model_validator(mode="after")
    def _check(self) -> LeafDeepParams:
        if len(set(self.approaches)) != len(self.approaches):
            raise ValueError("Each approach may appear only once")
        reg = get_registry()
        reg.ensure_loaded()
        for a in self.approaches:
            if a.startswith("measurements:"):
                if not _exists("classifier", a.split(":", 1)[1]):
                    raise ValueError(f"Unknown classifier in {a}")
            elif a in DEEP:
                spec = reg.get(DEEP[a][0])
                if not spec.runnable:
                    raise ValueError(f"{NAMES[a]} cannot run here: {deep.INSTALL}")
            else:
                raise ValueError(f"Unknown approach: {a}")
        if self.reference and self.reference not in self.approaches:
            raise ValueError("The reference approach must be one of the approaches")
        return self


class _Fixed:
    """Lets the ML lab's scoring read precomputed class probabilities."""

    def __init__(self, classes: list[str], proba: np.ndarray) -> None:
        self.classes_ = np.array(classes)
        self._p = proba

    def predict_proba(self, X: Any) -> np.ndarray:
        return self._p


def _name(a: str) -> str:
    if a.startswith("measurements:"):
        reg = get_registry()
        return f"Measurements + {reg.get('classifier:' + a.split(':', 1)[1]).name}"
    return NAMES[a]


@register(
    kind=PluginKind.ANALYSIS,
    key="leaf_deep",
    name="Crop health: deep image models",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Compares a CNN, ResNet-18 and EfficientNet-B0 with hand-crafted measurements on the same leaf photos.",
    description=(
        "Same seeded folds (grouped by leaf), metrics and corrected t-tests as the crop-health lab. Deep models run on "
        "the CPU with PyTorch: a small CNN trained from scratch, ImageNet ResNet-18 and EfficientNet-B0 frozen or with "
        "their last stage fine-tuned. Reports accuracy, per-class recall, training and prediction time and size."
    ),
    params=LeafDeepParams,
    layers=["fog", "cloud"],
    inputs=["A ZIP of leaf photos, one folder per class or a labels.csv"],
    outputs=["Leaderboard with corrected CIs", "Tests against the reference", "Per-class recall", "Cost per photo"],
    references=[
        "Mohanty, Hughes & Salathé, Using deep learning for image-based plant disease detection, "
        "Front. Plant Sci. 7 (2016) 1419.",
        "Nadeau & Bengio, Inference for the generalization error, Machine Learning 52 (2003) 239-281.",
        deep.BACKBONES["resnet"]["reference"],
        deep.BACKBONES["efficientnet"]["reference"],
    ],
    phase=7,
    tags=["ml", "analysis", "vision", "deep"],
)
class LeafDeep:
    def __init__(self, params: LeafDeepParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t_start = time.perf_counter()
        p = self.p
        reg = get_registry()
        progress(0.01, "Measuring the photos")
        chp = CropHealthParams(
            images=p.images,
            models=["majority"],
            folds=p.folds,
            repeats=p.repeats,
            seed=p.seed,
            max_per_class=p.max_per_class,
            importance=False,
        )
        prep, fs, use = prepare_images(chp, lambda f, m="": progress(0.01 + 0.09 * f, m))
        members = [fs.index.members[i] for i in use]
        classes = prep.classes
        y = prep.y
        yi = np.array([classes.index(c) for c in y])
        splits = splits_for(prep, p.folds, p.repeats, p.seed)
        ratio = 1.0 / (p.folds - 1)

        models = {
            a: (reg.create(DEEP[a][0], {**(p.approach_params.get(a) or {}), **DEEP[a][1]}) if a in DEEP else None)
            for a in p.approaches
        }
        reps: dict[str, np.ndarray] = {}
        rep_cost: dict[str, float] = {}
        backbones: dict[str, dict[str, Any]] = {}
        pixel_cache: dict[int, np.ndarray] = {}
        prep_share = 0.25

        def need(a: str) -> str:
            return "measurements" if a.startswith("measurements:") else models[a].representation

        wanted = sorted({need(a) for a in p.approaches})
        for j, r in enumerate(wanted):
            sub = lambda f, m="", j=j: progress(0.1 + prep_share * (j + f) / len(wanted), m)  # noqa: E731
            if r == "measurements":
                continue
            if r == "pixels":
                size = models["cnn"].p.image_size
                pixel_cache.setdefault(size, deep.load_pixels(fs.path, members, size, sub))
                reps[r] = pixel_cache[size]
                continue
            key = r.rsplit("_", 1)[0]
            if r in reps:
                continue
            if 224 not in pixel_cache:
                pixel_cache[224] = deep.load_pixels(fs.path, members, 224, lambda f, m="", sub=sub: sub(0.3 * f, m))
            keep_stem = f"{key}_stem" in wanted
            emb, stem, info = deep.backbone_outputs(
                key, pixel_cache[224], keep_stem, lambda f, m="", sub=sub: sub(0.3 + 0.7 * f, m)
            )
            reps[f"{key}_embedding"] = emb
            if stem is not None:
                reps[f"{key}_stem"] = stem
            backbones[key] = info
            rep_cost[f"{key}_embedding"] = info["seconds_per_photo"]

        scores = {a: {k: [] for k in METRICS} for a in p.approaches}
        fit_s = {a: [] for a in p.approaches}
        pred_ms = {a: [] for a in p.approaches}
        size: dict[str, int] = {}
        params_n: dict[str, int | None] = {}
        training: dict[str, list[dict[str, Any]]] = {a: [] for a in p.approaches}
        oof = {a: np.empty(len(y), dtype=object) for a in p.approaches}
        X_meas = prep.frame.X
        total = len(splits) * len(p.approaches)
        done = 0
        for i, (tr, te) in enumerate(splits):
            for a in p.approaches:
                progress(
                    0.1 + prep_share + (0.88 - prep_share) * done / total, f"Fold {i + 1} of {len(splits)}: {_name(a)}"
                )
                t0 = time.perf_counter()
                if a.startswith("measurements:"):
                    est = clone(_pipeline(prep, chp, "classifier", a.split(":", 1)[1]))
                    est.fit(X_meas[tr], y[tr])
                    t1 = time.perf_counter()
                    pred = est.predict(X_meas[te])
                    t2 = time.perf_counter()
                    s = _scores("classification", est, X_meas[te], y[te], pred)
                    if i == 0:
                        size[a] = len(pickle.dumps(est))
                        params_n[a] = None
                else:
                    R = reps[need(a)]
                    g = prep.groups[tr] if prep.groups is not None else None
                    m = reg.create(DEEP[a][0], {**(p.approach_params.get(a) or {}), **DEEP[a][1]})
                    m.fit(R[tr], yi[tr], g, len(classes), p.seed + i)
                    t1 = time.perf_counter()
                    proba = np.asarray(m.predict_proba(R[te]))
                    t2 = time.perf_counter()
                    if proba.shape[1] == len(classes):
                        full = proba
                    else:  # a class missing from this training fold gets probability 0
                        full = np.zeros((len(te), len(classes)))
                        full[:, sorted(set(yi[tr].tolist()))] = proba
                    pred = np.array(classes, dtype=object)[np.argmax(full, axis=1)]
                    s = _scores("classification", _Fixed(classes, full), None, y[te], pred)
                    if m.training:
                        training[a].append({"fold": i + 1, **{k: v for k, v in m.training.items() if k != "train_s"}})
                    if i == 0:
                        size[a] = m.size_bytes()
                        params_n[a] = m.parameters()
                fit_s[a].append(t1 - t0)
                pred_ms[a].append((t2 - t1) * 1e3 / max(1, len(te)))
                for k in METRICS:
                    scores[a][k].append(s[k])
                if i < p.folds:
                    oof[a][te] = pred
                done += 1

        table = {a: {k: cv_summary(scores[a][k], ratio) for k in METRICS} for a in p.approaches}
        ref = p.reference or max(p.approaches, key=lambda a: table[a]["f1_macro"]["mean"])
        tests = {
            k: compare_cv_to_reference({a: scores[a][k] for a in p.approaches}, ref, True, ratio)
            for k in ("f1_macro", "accuracy")
        }
        recall = {}
        for a in p.approaches:
            cm = confusion_matrix(y, oof[a].astype(str), labels=classes)
            recall[a] = {c: float(cm[j, j] / cm[j].sum()) if cm[j].sum() else None for j, c in enumerate(classes)}
        cm_ref = confusion_matrix(y, oof[ref].astype(str), labels=classes).tolist()
        cost = {}
        for a in p.approaches:
            r = need(a)
            bb = r.rsplit("_", 1)[0] if r.endswith(("_embedding", "_stem")) else None
            cost[a] = {
                "fit_s": cv_summary(fit_s[a], ratio),
                "predict_ms_per_photo": cv_summary(pred_ms[a], ratio),
                "trained_bytes": size[a],
                "trained_parameters": params_n[a],
                "backbone": bb,
                "backbone_parameters": backbones[bb]["parameters"] if bb else None,
                "backbone_seconds_per_photo": backbones[bb]["seconds_per_photo"] if bb else None,
            }
        src = p.images
        assert src is not None
        result = {
            "kind": "vision.deep",
            "title": "Crop health: deep image models",
            "data_origin": src.origin,
            "dataset": {
                "id": src.image_dataset_id,
                "name": src.name or fs.path.name,
                "origin": src.origin,
                "sha256": fs.digest,
                "rows": len(fs.index.members),
            },
            "params": p.model_dump(mode="json", exclude={"images"}),
            "photos": len(members),
            "classes": classes,
            "class_counts": {c: int((y == c).sum()) for c in classes},
            "grouped": prep.groups is not None,
            "cv": {"folds": p.folds, "repeats": p.repeats, "scores": len(splits)},
            "approaches": p.approaches,
            "names": {a: _name(a) for a in p.approaches},
            "metrics": METRICS,
            "table": table,
            "values": scores,
            "reference": ref,
            "tests": tests,
            "recall": recall,
            "confusion": {"approach": ref, "labels": classes, "matrix": cm_ref},
            "cost": cost,
            "backbones": backbones,
            "training": {a: t for a, t in training.items() if t},
            "measurements": len(FEATURE_NAMES),
            "notes": prep.notes + _notes(p, backbones),
            "provenance": _provenance(fs.digest),
        }
        result["runtime_s"] = time.perf_counter() - t_start
        progress(1.0, "Done")
        return result


def _notes(p: LeafDeepParams, backbones: dict[str, Any]) -> list[str]:
    notes = [
        f"{p.folds} folds x {p.repeats} repeats, the same seeded folds for every approach (whole leaves on one side "
        "when the collection marks them). Corrected resampled t-tests (Nadeau & Bengio 2003) against the reference, "
        "Holm-corrected.",
        "Deep models stop early on a seeded 15% of each training fold (whole leaves), never on the test fold.",
        "Frozen networks turn each photo into an embedding once, without its label; only the logistic regression on "
        "top learns from the training fold.",
    ]
    if backbones:
        notes.append(
            "Pretrained weights: "
            + "; ".join(f"{b['name']} {b['weights']} ({b['weights_file']})" for b in backbones.values())
            + ". They were trained on ImageNet photos, not on leaves."
        )
    return notes


def _provenance(digest: str) -> dict[str, Any]:
    import sklearn

    out = {
        "smartagri_core": __version__,
        "numpy": np.__version__,
        "scikit_learn": sklearn.__version__,
        "images_sha256": digest,
    }
    if deep.TORCH:
        import torch
        import torchvision

        out |= {"torch": torch.__version__, "torchvision": torchvision.__version__}
    return out
