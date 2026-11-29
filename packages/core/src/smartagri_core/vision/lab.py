"""Crop health: compare classifiers on a labelled collection of leaf photos, and diagnose new photos.

Every photo becomes a vector of colour, lesion, texture and shape measurements (:mod:`.features`); the
classifiers of the ML lab are then compared with exactly the ML lab's protocol (shared seeded folds, preprocessing
inside each training fold, corrected CIs and corrected t-tests against a reference). When the collection marks
groups (several photos of one leaf or plant), folds keep each group on one side, so near-duplicate photos cannot
inflate the scores.

A saved version is re-trained on demand. For a new photo it reports the predicted class with probabilities,
whether a leaf was found, and whether the photo is unlike every training photo (nearest-neighbour distance in the
standardised measurement space above the 99th percentile of the training photos' own distances). Advice shown
with a diagnosis comes only from text that someone entered for that class; otherwise only cautious generic
guidance is given.
"""

from __future__ import annotations

import contextlib
import time
import warnings
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sklearn.exceptions import ConvergenceWarning
from sklearn.neighbors import NearestNeighbors
from sklearn.pipeline import Pipeline

from smartagri_core.data.tables import Table
from smartagri_core.ml.data import Frame
from smartagri_core.ml.lab import Prepared, _exists, _pipeline, evaluate
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, register
from smartagri_core.status import CapabilityStatus
from smartagri_core.vision.archive import ImageIndex, ImageSource, index_archive, sha256_file
from smartagri_core.vision.features import (
    FEATURE_GROUPS,
    FEATURE_NAMES,
    FEATURE_VERSION,
    GROUP_LABELS,
    data_uri,
    features_from_bytes,
    overlay,
    thumbnail,
)

DEFAULT_IMAGE_MODELS = ["majority", "logistic_regression", "random_forest", "hist_gradient_boosting", "knn", "svm"]
LOW_CONFIDENCE = 0.6


class CropHealthParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_dataset_id: str | None = Field(
        None, title="Leaf images", description="A registered collection of labelled leaf photos."
    )
    images: ImageSource | None = Field(
        None, description="Filled in by the server from the collection. Set it yourself only from the command line."
    )
    models: list[str] = Field(default_factory=lambda: list(DEFAULT_IMAGE_MODELS), min_length=1, max_length=12)
    model_params: dict[str, dict[str, Any]] = Field(default_factory=dict)
    reference: str | None = Field(None, description="Model the others are tested against. Empty: the best.")
    folds: int = Field(5, ge=2, le=20)
    repeats: int = Field(5, ge=1, le=20)
    seed: int = Field(1, ge=0)
    image_size: int = Field(128, ge=64, le=256, description="Photos are resized to this many pixels square.")
    max_per_class: int | None = Field(
        None, ge=10, le=5000, description="Use at most this many seeded photos per class (faster on large sets)."
    )
    importance: bool = Field(True, description="Which families of measurements the reference model relies on.")
    impute: Literal["median"] = "median"
    scaling: Literal["standard"] = "standard"
    target: Literal["label"] = "label"

    @model_validator(mode="after")
    def _check(self) -> CropHealthParams:
        if len(set(self.models)) != len(self.models):
            raise ValueError("Each model may appear only once")
        for m in self.models:
            if not _exists("classifier", m):
                raise ValueError(f"Unknown or unavailable classifier: {m}")
        if self.reference and self.reference not in self.models:
            raise ValueError("The reference model must be one of the models")
        return self


@dataclass
class FeatureSet:
    X: np.ndarray
    leaf_found: np.ndarray
    index: ImageIndex
    digest: str
    path: Path


def _cache_path(path: Path, digest: str, size: int) -> Path:
    return path.with_name(f"{path.name}.features-v{FEATURE_VERSION}-{size}-{digest[:12]}.npz")


def extract_features(source: ImageSource | None, size: int, progress: ProgressReporter = null_progress) -> FeatureSet:
    """Measurements for every photo of the collection, cached beside the archive (keyed by its SHA-256)."""
    if source is None:
        raise ValueError("Choose a registered collection of leaf images or, from the command line, give 'images'")
    path = Path(source.path)
    if not path.is_file():
        raise ValueError(f"The image archive is missing: {path.name}")
    digest = sha256_file(path)
    if source.sha256 and digest != source.sha256:
        raise ValueError("The image archive has changed since it was registered; register it again")
    index = index_archive(path)
    cache = _cache_path(path, digest, size)
    if cache.is_file():
        try:
            with np.load(cache, allow_pickle=False) as z:
                if list(z["members"]) == index.members:
                    return FeatureSet(z["X"], z["leaf"], index, digest, path)
        except (OSError, KeyError, ValueError):
            pass
    X = np.zeros((len(index.members), len(FEATURE_NAMES)))
    leaf = np.zeros(len(index.members), dtype=bool)
    bad: list[str] = []
    with zipfile.ZipFile(path) as zf:
        for i, member in enumerate(index.members):
            try:
                X[i], info = features_from_bytes(zf.read(member), size)
                leaf[i] = info["leaf_found"]
            except Exception:  # noqa: BLE001 - an unreadable photo is reported, not fatal
                bad.append(member)
                X[i] = np.nan
            if i % 25 == 0 or i == len(index.members) - 1:
                progress(0.02 + 0.38 * (i + 1) / len(index.members), f"Measuring photo {i + 1} of {len(index.members)}")
    if bad:
        keep = [i for i, m in enumerate(index.members) if m not in set(bad)]
        index = ImageIndex(
            [index.members[i] for i in keep],
            [index.labels[i] for i in keep],
            [index.groups[i] for i in keep] if index.groups is not None else None,
            {**index.skipped, "could not be decoded": len(bad)},
        )
        X, leaf = X[keep], leaf[keep]
    with contextlib.suppress(OSError):  # a read-only folder only loses the cache
        np.savez_compressed(cache, X=X, leaf=leaf, members=np.asarray(index.members))
    return FeatureSet(X, leaf, index, digest, path)


def prepare_images(
    p: CropHealthParams, progress: ProgressReporter = null_progress
) -> tuple[Prepared, FeatureSet, np.ndarray]:
    """Measurements, labels and groups as an ML lab ``Prepared``; also returns the indices of the photos used."""
    fs = extract_features(p.images, p.image_size, progress)
    labels = np.asarray(fs.index.labels, dtype=object)
    groups = np.asarray(fs.index.groups, dtype=object) if fs.index.groups is not None else None
    use = np.arange(len(labels))
    notes: list[str] = []
    if fs.index.skipped:
        notes.append("Skipped in the archive: " + "; ".join(f"{n} {why}" for why, n in fs.index.skipped.items()) + ".")
    if p.max_per_class:
        rng = np.random.default_rng([p.seed, 0xF0])
        chosen = []
        for c in sorted(set(labels.tolist())):
            idx = np.flatnonzero(labels == c)
            chosen.append(np.sort(rng.choice(idx, size=min(p.max_per_class, idx.size), replace=False)))
        use = np.sort(np.concatenate(chosen))
        if use.size < labels.size:
            notes.append(
                f"A seeded sample of at most {p.max_per_class} photos per class was used ({use.size} of {labels.size})."
            )
    unit = groups if groups is not None else np.arange(labels.size).astype(str).astype(object)
    per_class = {c: len(set(unit[use][labels[use] == c].tolist())) for c in set(labels[use].tolist())}
    rare = sorted(c for c, k in per_class.items() if k < p.folds)
    if rare:
        notes.append(
            f"Left out {len(rare)} class(es) with fewer than {p.folds} {'groups' if groups is not None else 'photos'}: "
            + ", ".join(rare[:10])
        )
        use = use[~np.isin(labels[use], rare)]
    y = labels[use].astype(str)
    classes = sorted(set(y.tolist()))
    if len(classes) < 2:
        raise ValueError("At least two classes with enough photos are needed")
    no_leaf = int((~fs.leaf_found[use]).sum())
    if no_leaf:
        notes.append(
            f"No leaf could be separated from the background in {no_leaf} photo(s); the whole photo was measured. "
            "Plain backgrounds work best."
        )
    if groups is not None:
        notes.append(f"Folds keep each of the {len(set(groups[use].tolist()))} groups from labels.csv on one side.")
    X = np.empty((use.size, len(FEATURE_NAMES)), dtype=object)
    X[:] = fs.X[use]
    frame = Frame(X, list(FEATURE_NAMES), list(range(len(FEATURE_NAMES))), [], len(labels), use)
    prep = Prepared(
        Table([], [], "zip"),
        fs.digest,
        "classification",
        frame,
        y,
        classes,
        notes,
        groups=groups[use] if groups is not None else None,
        importance_groups={GROUP_LABELS[g]: cols for g, cols in FEATURE_GROUPS.items()},
    )
    return prep, fs, use


@register(
    kind=PluginKind.ANALYSIS,
    key="crop_health",
    name="Crop health: leaf-image classification",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Compares classifiers on labelled leaf photos using colour, lesion, texture and shape measurements.",
    description=(
        "Measures each photo on the CPU (no GPU, no downloaded weights) and compares the ML lab's classifiers with "
        "its protocol: shared seeded folds (grouped when photos of one leaf are marked), corrected CIs and tests, "
        "confusion matrices, misclassified examples and which families of measurements matter."
    ),
    params=CropHealthParams,
    layers=["edge", "fog", "cloud"],
    inputs=["A ZIP of leaf photos, one folder per class or a labels.csv"],
    outputs=["Leaderboard with corrected CIs", "Confusion matrix", "Misclassified photos", "Feature-family importance"],
    references=[
        "Mohanty, Hughes & Salathé, Using deep learning for image-based plant disease detection, "
        "Front. Plant Sci. 7 (2016) 1419.",
        "Ojala, Pietikäinen & Mäenpää, Multiresolution gray-scale and rotation invariant texture classification "
        "with local binary patterns, IEEE TPAMI 24 (2002).",
        "Haralick, Shanmugam & Dinstein, Textural features for image classification, IEEE TSMC 3 (1973).",
    ],
    phase=6,
    tags=["ml", "analysis", "vision"],
)
class CropHealth:
    def __init__(self, params: CropHealthParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        progress(0.01, "Reading the image archive")
        prep, fs, use = prepare_images(p, progress)
        oof: dict[str, np.ndarray] = {}

        def later(frac: float, msg: str = "") -> None:
            progress(0.4 + 0.6 * frac, msg)

        result = evaluate(prep, p, later, oof)
        src = p.images
        assert src is not None
        members = [fs.index.members[i] for i in use]
        ref = result["reference"]
        wrong = [i for i in range(len(members)) if str(oof[ref][i]) != prep.y[i]]
        rng = np.random.default_rng([p.seed, 0xE1])
        shown = sorted(rng.choice(wrong, size=min(12, len(wrong)), replace=False).tolist()) if wrong else []
        with zipfile.ZipFile(fs.path) as zf:
            examples: dict[str, list[str]] = {}
            for c in prep.classes:
                idx = [i for i in range(len(members)) if prep.y[i] == c][:3]
                examples[c] = [data_uri(thumbnail(zf.read(members[i]), 80)) for i in idx]
            misclassified = [
                {
                    "file": members[i],
                    "true": prep.y[i],
                    "predicted": str(oof[ref][i]),
                    "thumbnail": data_uri(thumbnail(zf.read(members[i]), 96)),
                }
                for i in shown
            ]
        result["data"]["columns"] = [f"{len(FEATURE_NAMES)} image measurements"]
        result = {
            "title": "Crop health: leaf-image classification",
            "data_origin": src.origin,
            "dataset": {
                "id": src.image_dataset_id,
                "name": src.name or fs.path.name,
                "origin": src.origin,
                "sha256": fs.digest,
                "rows": len(fs.index.members),
                "columns": len(FEATURE_NAMES),
            },
            "params": p.model_dump(mode="json", exclude={"images"}),
            "input": "images",
            "target": "class",
            **{k: v for k, v in result.items() if k != "target"},
            "images": {
                "count": len(members),
                "size": p.image_size,
                "features": len(FEATURE_NAMES),
                "families": {GROUP_LABELS[g]: len(c) for g, c in FEATURE_GROUPS.items()},
                "no_leaf": int((~fs.leaf_found[use]).sum()),
                "examples": examples,
                "misclassified": misclassified,
                "misclassified_total": len(wrong),
            },
        }
        result["summary"]["photos"] = len(members)
        result["runtime_s"] = time.perf_counter() - t0
        progress(1.0, "Done")
        return result


# --- saved versions: re-training and diagnosis ----------------------------------------------------------


def guidance(
    label: str,
    confidence: float | None,
    leaf_found: bool,
    unusual: bool,
    advice: str | None,
    in_training: bool = False,
) -> dict[str, Any]:
    """What to tell the user about one diagnosis. Never invents treatments: advice text comes from the collection."""
    cautions: list[str] = []
    if in_training:
        cautions.append(
            "This photo (or an identical one) is in the training collection, so the model has seen it: the result "
            "says nothing about how well the model works on new photos."
        )
    if not leaf_found:
        cautions.append(
            "No leaf could be separated from the background. Retake the photo of a single leaf on a plain background."
        )
    if unusual:
        cautions.append(
            "This photo is unlike every training photo (other crop, camera, lighting or background), so the "
            "prediction may be meaningless."
        )
    if confidence is not None and confidence < LOW_CONFIDENCE:
        cautions.append("The model is uncertain between several classes. Take more photos of affected leaves.")
    healthy = "healthy" in label.lower()
    if unusual or not leaf_found:
        text = "No advice: the prediction is not trustworthy for this photo (see the cautions above)."
        return {"advice": text, "advice_source": "withheld", "cautions": cautions, "reliable": False}
    if advice:
        text, source = advice, "collection"
    elif healthy:
        text, source = "The model sees no disease on this leaf. Keep checking the crop regularly.", "generic"
    else:
        text = (
            f"Possible {label.replace('_', ' ')}. Confirm with a local agricultural extension officer or plant "
            "pathologist before treating; do not apply pesticides on the basis of this prediction alone."
        )
        source = "generic"
    return {"advice": text, "advice_source": source, "cautions": cautions, "reliable": not cautions}


@dataclass
class TrainedImageModel:
    pipeline: Pipeline
    classes: list[str]
    size: int
    neighbours: NearestNeighbors
    threshold: float
    photos: int
    digest: str
    background: np.ndarray | None = None

    def explain_families(self, X: np.ndarray, k: int) -> dict[str, Any] | None:
        from smartagri_core.xai.shapley import shapley

        if self.background is None:
            return None
        names = [GROUP_LABELS[g] for g in FEATURE_GROUPS]
        r = shapley(
            lambda rows: self.pipeline.predict_proba(rows)[:, k], X[0], self.background, list(FEATURE_GROUPS.values())
        )
        fams = [{"family": n, "contribution": float(c)} for n, c in zip(names, r["phi"], strict=True)]
        fams.sort(key=lambda f: -abs(f["contribution"]))
        return {"base": r["base"], "value": r["fx"], "families": fams, "method": r["method"], "note": _family_note()}

    def diagnose(self, images: list[tuple[str, bytes]], advice: dict[str, str] | None = None) -> list[dict[str, Any]]:
        out = []
        advice = advice or {}
        for name, data in images:
            try:
                vec, info = features_from_bytes(data, self.size)
            except Exception:  # noqa: BLE001 - one unreadable upload should not fail the others
                out.append({"file": name, "error": "This file could not be read as an image."})
                continue
            X = np.empty((1, vec.size), dtype=object)
            X[0] = vec
            proba = self.pipeline.predict_proba(X)[0]
            classes = [str(c) for c in self.pipeline.classes_]
            order = np.argsort(-proba)
            label = classes[order[0]]
            z = self.pipeline.named_steps["prep"].transform(X)
            dist = float(self.neighbours.kneighbors(z, n_neighbors=1)[0][0, 0])
            unusual = dist > self.threshold
            in_training = dist < 1e-5  # identical measurements (allowing for rounding)
            row = {
                "file": name,
                "prediction": label,
                "confidence": float(proba[order[0]]),
                "top": [{"class": classes[k], "probability": float(proba[k])} for k in order[:3]],
                "leaf_found": info["leaf_found"],
                "leaf_share": info["leaf_share"],
                "distance": dist,
                "distance_threshold": self.threshold,
                "unusual": unusual,
                "in_training": in_training,
                "thumbnail": data_uri(thumbnail(data, 160)),
            }
            row["overlay"] = data_uri(overlay(data, 160))
            row["explanation"] = self.explain_families(X, classes.index(label))
            row |= guidance(label, row["confidence"], info["leaf_found"], unusual, advice.get(label), in_training)
            out.append(row)
        return out


def _family_note() -> str:
    return (
        "Shapley contributions of each family of measurements to the probability of the predicted class, against "
        "the average over training photos. Exact (4 families, every subset evaluated)."
    )


def train_final_images(params: CropHealthParams, model: str) -> TrainedImageModel:
    prep, fs, _ = prepare_images(params)
    if not _exists("classifier", model):
        raise ValueError(f"{model} is not available as a classifier")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        pipe = _pipeline(prep, params, "classifier", model).fit(prep.frame.X, prep.y)
    if not hasattr(pipe, "predict_proba"):
        raise ValueError(f"{model} gives no class probabilities, so it cannot report confidence")
    Z = pipe.named_steps["prep"].transform(prep.frame.X)
    nn = NearestNeighbors(n_neighbors=2).fit(Z)
    d = nn.kneighbors(Z)[0][:, 1]
    threshold = float(np.quantile(d, 0.99)) if d.size else float("inf")
    from smartagri_core.ml.data import subsample

    bg = prep.frame.X[subsample(prep.frame.n, 50, params.seed)]
    return TrainedImageModel(
        pipe, prep.classes, params.image_size, nn, max(threshold, 1e-9), prep.frame.n, fs.digest, bg
    )


def class_counts(index: ImageIndex) -> dict[str, int]:
    return dict(Counter(index.labels))
