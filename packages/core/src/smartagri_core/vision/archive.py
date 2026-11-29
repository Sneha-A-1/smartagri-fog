"""Labelled leaf-image collections in a ZIP file.

Two layouts are accepted:

* one folder per class (``healthy/img1.jpg``, ``early_blight/img7.png``; a single top folder is ignored);
* a ``labels.csv`` at the top with columns ``file,label`` and optionally ``group``. A group is something that should
  never be split between training and testing, such as several photos of the same leaf or plant.

Files are read straight from the archive and never extracted to disk, so names in the archive cannot write
anywhere. The archive's size, number of images and per-image size are limited (also against "zip bombs").
"""

from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
MAX_IMAGES = 20_000
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_CLASSES = 60


class ArchiveError(ValueError):
    pass


class ImageSource(BaseModel):
    """Where an image collection's ZIP is. The server fills this in from ``image_dataset_id``."""

    model_config = ConfigDict(extra="forbid")

    image_dataset_id: str | None = None
    name: str = ""
    path: str
    origin: Literal["real", "synthetic", "derived"] = "real"
    sha256: str = ""


@dataclass
class ImageIndex:
    members: list[str]
    labels: list[str]
    groups: list[str] | None
    skipped: dict[str, int] = field(default_factory=dict)  # reason -> count

    @property
    def classes(self) -> dict[str, int]:
        return dict(sorted(Counter(self.labels).items()))

    def summary(self) -> dict[str, object]:
        return {
            "images": len(self.members),
            "classes": self.classes,
            "grouped": self.groups is not None,
            "groups": len(set(self.groups)) if self.groups is not None else None,
            "skipped": self.skipped,
        }


def _hidden(p: PurePosixPath) -> bool:
    return any(part.startswith(".") or part == "__MACOSX" for part in p.parts)


def index_archive(data: bytes | Path) -> ImageIndex:
    """List the labelled images of a ZIP (bytes or a path) and check its limits."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data) if isinstance(data, bytes) else data)
    except zipfile.BadZipFile:
        raise ArchiveError("This is not a valid ZIP file") from None
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        total = sum(i.file_size for i in infos)
        if total > MAX_TOTAL_BYTES:
            raise ArchiveError("The archive unpacks to more than 2 GB; split it or resize the photos")
        skipped: Counter[str] = Counter()
        images: dict[str, zipfile.ZipInfo] = {}
        csv_info = None
        for info in infos:
            p = PurePosixPath(info.filename)
            if _hidden(p):
                continue
            if p.name.lower() == "labels.csv":
                if csv_info is None or len(p.parts) < len(PurePosixPath(csv_info.filename).parts):
                    csv_info = info  # the one nearest the top
                continue
            if p.suffix.lower() not in IMAGE_EXT:
                skipped["not an image file"] += 1
                continue
            if info.file_size > MAX_IMAGE_BYTES:
                skipped["larger than 20 MB"] += 1
                continue
            images[info.filename] = info
        if not images:
            raise ArchiveError("No images (JPEG, PNG, BMP, TIFF or WebP) were found in the archive")
        if len(images) > MAX_IMAGES:
            raise ArchiveError(f"The archive has {len(images)} images; the limit is {MAX_IMAGES}")
        if csv_info is not None:
            return _from_csv(zf.read(csv_info), csv_info.filename, images, skipped)
        return _from_folders(sorted(images), skipped)


def _from_folders(names: list[str], skipped: Counter[str]) -> ImageIndex:
    paths = [PurePosixPath(n) for n in names]
    # Drop a common top folder (the usual result of zipping a folder).
    while all(len(p.parts) > 2 for p in paths) and len({p.parts[0] for p in paths}) == 1:
        paths = [PurePosixPath(*p.parts[1:]) for p in paths]
    members, labels = [], []
    for name, p in zip(names, paths, strict=True):
        if len(p.parts) < 2:
            skipped["not inside a class folder"] += 1
            continue
        members.append(name)
        labels.append(p.parts[0].strip())
    return _check(ImageIndex(members, labels, None, dict(skipped)))


def _from_csv(raw: bytes, csv_name: str, images: dict[str, zipfile.ZipInfo], skipped: Counter[str]) -> ImageIndex:
    base = PurePosixPath(csv_name).parent
    text = raw.decode("utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or not {"file", "label"} <= {k.strip().lower() for k in rows[0]}:
        raise ArchiveError("labels.csv needs the columns file and label (and optionally group)")
    by_lower = {k.lower(): k for k in images}
    members, labels, groups = [], [], []
    has_group = any(k.strip().lower() == "group" for k in rows[0])
    for row in rows:
        r = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        if not r.get("file") or not r.get("label"):
            skipped["labels.csv row without file or label"] += 1
            continue
        key = str(base / r["file"]) if str(base) != "." else r["file"]
        name = key if key in images else by_lower.get(key.lower())
        if name is None:
            skipped["listed in labels.csv but not in the archive"] += 1
            continue
        members.append(name)
        labels.append(r["label"])
        groups.append(r.get("group") or name)
    return _check(ImageIndex(members, labels, groups if has_group else None, dict(skipped)))


def _check(idx: ImageIndex) -> ImageIndex:
    if len(idx.classes) < 2:
        raise ArchiveError("At least two classes are needed (one folder, or one label, per class)")
    if len(idx.classes) > MAX_CLASSES:
        raise ArchiveError(f"More than {MAX_CLASSES} classes were found; check the folder layout")
    return idx


def read_member(path: Path, member: str) -> bytes:
    with zipfile.ZipFile(path) as zf:
        return zf.read(member)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
