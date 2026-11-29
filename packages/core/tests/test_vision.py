"""Phase 6b: leaf-image archives, measurements and the crop-health analysis."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from smartagri_core import get_registry
from smartagri_core.vision.archive import ArchiveError, index_archive
from smartagri_core.vision.features import FEATURE_GROUPS, FEATURE_NAMES, extract, features_from_bytes, leaf_mask
from smartagri_core.vision.lab import CropHealthParams, guidance, train_final_images
from smartagri_core.vision.samples import CLASSES, leaves_zip


@pytest.fixture(scope="module")
def archive_bytes() -> bytes:
    return leaves_zip(leaves_per_class=8, seed=3)


@pytest.fixture
def source(tmp_path: Path, archive_bytes: bytes) -> dict:
    p = tmp_path / "leaves.zip"
    p.write_bytes(archive_bytes)
    return {"path": str(p), "origin": "synthetic", "name": "test leaves"}


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n, d in files.items():
            zf.writestr(n, d)
    return buf.getvalue()


def _png(color: tuple[int, int, int] = (40, 140, 40)) -> bytes:
    im = Image.new("RGB", (60, 60), (210, 210, 210))
    im.paste(color, (15, 15, 45, 45))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def test_archive_layouts(archive_bytes: bytes) -> None:
    idx = index_archive(archive_bytes)  # labels.csv with groups
    assert sorted(idx.classes) == sorted(CLASSES) and idx.groups is not None and len(set(idx.groups)) == 40
    folders = _zip(
        {
            "top/a/1.png": _png(),
            "top/a/2.jpg": _png(),
            "top/b/3.png": _png(),
            "top/readme.md": b"x",
            "__MACOSX/a/._1.png": b"",
        }
    )
    idx = index_archive(folders)
    assert idx.classes == {"a": 2, "b": 1} and idx.groups is None
    assert idx.skipped == {"not an image file": 1}
    csv_buf = io.StringIO()
    csv.writer(csv_buf).writerows([["file", "label"], ["x.png", "rust"], ["y.png", "healthy"], ["missing.png", "rust"]])
    idx = index_archive(_zip({"x.png": _png(), "y.png": _png(), "labels.csv": csv_buf.getvalue().encode()}))
    assert idx.classes == {"healthy": 1, "rust": 1} and idx.skipped["listed in labels.csv but not in the archive"] == 1
    for bad, msg in [
        (b"nope", "not a valid ZIP"),
        (_zip({"a/1.png": _png()}), "two classes"),
        (_zip({"a.txt": b"x"}), "No images"),
    ]:
        with pytest.raises(ArchiveError, match=msg):
            index_archive(bad)


def test_measurements_find_the_leaf_and_its_symptoms() -> None:
    assert len(FEATURE_NAMES) == sum(len(v) for v in FEATURE_GROUPS.values()) == len(set(FEATURE_NAMES))
    rgb = np.full((64, 64, 3), 0.82)
    rgb[16:48, 12:52] = [0.25, 0.55, 0.2]  # green leaf
    mask = leaf_mask(rgb)
    assert 0.25 < mask.mean() < 0.4 and mask[32, 32] and not mask[2, 2]
    healthy, info = extract(rgb)
    assert info["leaf_found"] and abs(info["leaf_share"] - 0.3125) < 0.05
    spotted = rgb.copy()
    spotted[24:30, 20:26] = [0.35, 0.2, 0.08]  # brown spot inside the leaf
    spotted[36:40, 40:44] = [0.35, 0.2, 0.08]
    sick, _ = extract(spotted)
    i = FEATURE_NAMES.index
    assert sick[i("brown_share")] > healthy[i("brown_share")] and sick[i("spots_per_1000px")] > 0
    assert healthy[i("green_share")] > 0.9
    empty, info = extract(np.full((64, 64, 3), 0.8))
    assert not info["leaf_found"] and np.isfinite(empty).all()
    v1, _ = features_from_bytes(_png(), 64)
    v2, _ = features_from_bytes(_png(), 64)
    assert np.array_equal(v1, v2)


def test_crop_health_is_reproducible_grouped_and_cached(source: dict) -> None:
    params = {
        "images": source,
        "models": ["majority", "logistic_regression", "random_forest"],
        "folds": 3,
        "repeats": 2,
    }
    params["model_params"] = {"random_forest": {"n_estimators": 30}}
    a = get_registry().create("analysis:crop_health", params).run()
    cache = list(Path(source["path"]).parent.glob("leaves.zip.features-*.npz"))
    assert len(cache) == 1
    b = get_registry().create("analysis:crop_health", params).run()  # from the cache
    strip = lambda r: {k: v for k, v in json.loads(json.dumps(r)).items() if k not in ("runtime_s", "timing")}  # noqa: E731
    assert strip(a) == strip(b)
    assert a["input"] == "images" and a["cv"]["grouped"] and a["data_origin"] == "synthetic"
    assert a["table"]["logistic_regression"]["f1_macro"]["mean"] > 0.8 > a["table"]["majority"]["f1_macro"]["mean"]
    # Grouped folds: the two photos of a leaf are never split between training and testing.
    from smartagri_core.ml.lab import splits_for
    from smartagri_core.vision.lab import prepare_images

    prep, _, _ = prepare_images(CropHealthParams(**params))
    for tr, te in splits_for(prep, 3, 2, 1):
        assert not set(prep.groups[tr]) & set(prep.groups[te])
    names = [f["name"] for f in a["importance"]["features"]]
    assert sorted(names) == sorted(["Colour", "Lesions and spots", "Texture", "Leaf shape and size"])
    assert set(a["images"]["examples"]) == set(CLASSES) and a["images"]["count"] == 80
    capped = get_registry().create("analysis:crop_health", params | {"max_per_class": 10, "repeats": 1}).run()
    assert capped["images"]["count"] == 50


def test_validation_and_changed_archive(source: dict) -> None:
    with pytest.raises(ValueError, match="Unknown or unavailable classifier"):
        CropHealthParams(images=source, models=["ridge"])
    with pytest.raises(ValueError, match="changed"):
        get_registry().create("analysis:crop_health", {"images": source | {"sha256": "0" * 64}}).run()
    with pytest.raises(ValueError, match="registered collection"):
        get_registry().create("analysis:crop_health", {}).run()


def test_diagnosis_guidance_and_unusual_photos(source: dict, archive_bytes: bytes) -> None:
    p = CropHealthParams(images=source, models=["logistic_regression"], folds=3)
    m1, m2 = train_final_images(p, "logistic_regression"), train_final_images(p, "logistic_regression")
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        photos = [(n, zf.read(n)) for n in ("leaf_spot/leaf_spot_001_1.jpg", "healthy/healthy_002_1.jpg")]
    odd = io.BytesIO()
    Image.new("RGB", (100, 100), (250, 0, 250)).save(odd, "PNG")
    photos.append(("odd.png", odd.getvalue()))
    a = m1.diagnose(photos, {"leaf_spot": "Expert text"})
    b = m2.diagnose(photos, {"leaf_spot": "Expert text"})
    assert [x["prediction"] for x in a] == [x["prediction"] for x in b]
    assert (
        a[0]["prediction"] == "leaf_spot" and a[0]["advice"] == "Expert text" and a[0]["advice_source"] == "collection"
    )
    assert a[1]["prediction"] == "healthy" and a[1]["advice_source"] == "generic"
    assert a[2]["unusual"] and not a[2]["reliable"] and not a[2]["in_training"]
    assert a[2]["advice_source"] == "withheld"
    assert a[0]["in_training"] and "training collection" in a[0]["cautions"][0]  # the photo is in the archive
    assert m1.diagnose([("bad.jpg", b"xx")])[0]["error"]
    g = guidance("early_blight", 0.4, True, False, None)
    assert "extension officer" in g["advice"] and "uncertain" in g["cautions"][0] and not g["reliable"]
    assert guidance("healthy", 0.9, True, False, None)["reliable"]


def test_plantvillage_zip_builder(tmp_path: Path) -> None:
    from smartagri_core.vision.plantvillage import build

    repo = tmp_path / "pv"
    for cls in ("Tomato___healthy", "Tomato___Early_blight", "Potato___healthy"):
        (repo / "raw" / "color" / cls).mkdir(parents=True)
    for i in range(4):
        (repo / "raw/color/Tomato___healthy" / f"a{i}___RS_HL {i}.JPG").write_bytes(_png())
        (repo / "raw/color/Tomato___Early_blight" / f"b{i}___RS_Erly.B {i}.JPG").write_bytes(_png((120, 80, 30)))
    (repo / "leaf-map.json").write_text(
        json.dumps({"rs_hl 0": ["Tomato___healthy:::1.0"], "rs_hl 1": ["Tomato___healthy:::1.0"]})
    )
    info = build(repo, "Tomato", 3, tmp_path / "out.zip")
    assert info == {"photos": 6, "classes": 2, "matched_to_leaves": info["matched_to_leaves"], "groups": info["groups"]}
    idx = index_archive(tmp_path / "out.zip")
    assert idx.classes == {"Early_blight": 3, "healthy": 3} and idx.groups is not None
    assert len(set(idx.groups)) == 6 - max(0, info["matched_to_leaves"] - 1)
