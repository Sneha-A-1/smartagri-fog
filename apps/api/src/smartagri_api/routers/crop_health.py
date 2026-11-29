"""Leaf-image collections for crop health: upload, browse, per-class advice, and diagnosis with saved models."""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from smartagri_core.vision.archive import ArchiveError, index_archive
from smartagri_core.vision.features import data_uri, thumbnail
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from smartagri_api.config import get_settings
from smartagri_api.db import get_session
from smartagri_api.deps import audit, require
from smartagri_api.models import ImageDataset, MlModel, Project, User

router = APIRouter(tags=["crop health"])

Origin = Literal["real", "synthetic", "derived"]
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024
MAX_DIAGNOSE_FILES = 20
MAX_DIAGNOSE_BYTES = 20 * 1024 * 1024


class ImageDatasetOut(BaseModel):
    id: str
    name: str
    description: str
    filename: str
    size_bytes: int
    images: int
    classes: dict[str, int]
    grouped: bool
    groups: int | None
    skipped: dict[str, int]
    origin: str
    source_note: str
    advice: dict[str, str]
    sha256: str
    created_at: str


class ImageDatasetPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    origin: Origin | None = None
    source_note: str | None = None
    advice: dict[str, str] | None = Field(
        None, description="Advice per class, written by a person. Empty text removes it."
    )


class Example(BaseModel):
    file: str
    label: str
    thumbnail: str


class DiagnoseOut(BaseModel):
    model_id: str
    model_name: str
    data_origin: str
    results: list[dict[str, Any]]
    note: str


def image_dir(image_dataset_id: str) -> Path:
    return get_settings().data_dir.resolve() / "image_datasets" / image_dataset_id


def archive_path(d: ImageDataset) -> Path:
    return image_dir(d.id) / d.filename


def _out(d: ImageDataset) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "description": d.description,
        "filename": d.filename,
        "size_bytes": d.size_bytes,
        "images": d.images,
        "classes": dict(d.classes or {}),
        "grouped": d.grouped,
        "groups": d.groups,
        "skipped": dict(d.skipped or {}),
        "origin": d.origin,
        "source_note": d.source_note,
        "advice": dict(d.advice or {}),
        "sha256": d.sha256,
        "created_at": d.created_at.isoformat(),
    }


def _get(session: Session, image_dataset_id: str) -> ImageDataset:
    d = session.get(ImageDataset, image_dataset_id)
    if d is None:
        raise HTTPException(404, "Image collection not found")
    return d


@router.get("/image-datasets", response_model=list[ImageDatasetOut])
def list_image_datasets(
    session: Session = Depends(get_session), _: User = Depends(require("project:read"))
) -> list[dict[str, Any]]:
    return [_out(d) for d in session.scalars(select(ImageDataset).order_by(ImageDataset.created_at.desc()))]


@router.post("/image-datasets", response_model=ImageDatasetOut, status_code=201)
async def upload_image_dataset(
    file: UploadFile = File(...),
    name: str = Form(""),
    origin: Origin = Form(...),
    source_note: str = Form(""),
    description: str = Form(""),
    project_id: str | None = Form(None),
    session: Session = Depends(get_session),
    user: User = Depends(require("project:write")),
) -> dict[str, Any]:
    filename = Path(file.filename or "leaves.zip").name
    if not filename.lower().endswith(".zip"):
        raise HTTPException(422, "Upload the photos as one ZIP file")
    if project_id and session.get(Project, project_id) is None:
        raise HTTPException(404, "Project not found")
    d = ImageDataset(
        name=name.strip() or Path(filename).stem,
        description=description,
        filename=filename,
        origin=origin,
        source_note=source_note,
        project_id=project_id,
        created_by=user.id,
    )
    session.add(d)
    session.flush()
    folder = image_dir(d.id)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    digest = hashlib.sha256()
    size = 0
    try:
        with target.open("wb") as fh:  # stream to disk: archives can be large
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > MAX_ARCHIVE_BYTES:
                    raise HTTPException(413, "Archives up to 1 GB are accepted; resize the photos or split the set")
                digest.update(chunk)
                fh.write(chunk)
        idx = await run_in_threadpool(index_archive, target)
    except ArchiveError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        session.rollback()
        raise HTTPException(422, str(exc)) from None
    except HTTPException:
        shutil.rmtree(folder, ignore_errors=True)
        session.rollback()
        raise
    summary = idx.summary()
    d.size_bytes = size
    d.images = int(summary["images"])  # type: ignore[arg-type]
    d.classes = idx.classes
    d.grouped = idx.groups is not None
    d.groups = summary["groups"]  # type: ignore[assignment]
    d.skipped = idx.skipped
    d.sha256 = digest.hexdigest()
    audit(session, user, "image_dataset.upload", "image_dataset", d.id, file=filename, images=d.images)
    session.commit()
    return _out(d)


@router.get("/image-datasets/{image_dataset_id}", response_model=ImageDatasetOut)
def get_image_dataset(
    image_dataset_id: str, session: Session = Depends(get_session), _: User = Depends(require("project:read"))
) -> dict[str, Any]:
    return _out(_get(session, image_dataset_id))


@router.patch("/image-datasets/{image_dataset_id}", response_model=ImageDatasetOut)
def update_image_dataset(
    image_dataset_id: str,
    body: ImageDatasetPatch,
    session: Session = Depends(get_session),
    user: User = Depends(require("project:write")),
) -> dict[str, Any]:
    d = _get(session, image_dataset_id)
    for field in ("name", "description", "origin", "source_note"):
        value = getattr(body, field)
        if value is not None:
            setattr(d, field, value)
    if body.advice is not None:
        unknown = [c for c in body.advice if c not in (d.classes or {})]
        if unknown:
            raise HTTPException(422, f"Not a class of this collection: {', '.join(unknown)}")
        merged = {**(d.advice or {}), **{c: t.strip() for c, t in body.advice.items()}}
        d.advice = {c: t for c, t in merged.items() if t}
    audit(
        session,
        user,
        "image_dataset.update",
        "image_dataset",
        d.id,
        fields=body.model_dump(exclude_none=True, exclude={"advice"}),
    )
    session.commit()
    return _out(d)


@router.delete("/image-datasets/{image_dataset_id}", status_code=204)
def delete_image_dataset(
    image_dataset_id: str, session: Session = Depends(get_session), user: User = Depends(require("project:write"))
) -> Response:
    d = _get(session, image_dataset_id)
    shutil.rmtree(image_dir(d.id), ignore_errors=True)
    session.delete(d)
    audit(session, user, "image_dataset.delete", "image_dataset", image_dataset_id, name=d.name)
    session.commit()
    return Response(status_code=204)


@router.get("/image-datasets/{image_dataset_id}/examples", response_model=list[Example])
def examples(
    image_dataset_id: str,
    per_class: int = 4,
    session: Session = Depends(get_session),
    _: User = Depends(require("project:read")),
) -> list[dict[str, Any]]:
    d = _get(session, image_dataset_id)
    path = archive_path(d)
    if not path.is_file():
        raise HTTPException(410, "The archive is missing from the data folder")
    idx = index_archive(path)
    per_class = max(1, min(per_class, 12))
    seen: dict[str, int] = {}
    out = []
    with zipfile.ZipFile(path) as zf:
        for member, label in zip(idx.members, idx.labels, strict=True):
            if seen.get(label, 0) >= per_class:
                continue
            seen[label] = seen.get(label, 0) + 1
            try:
                jpeg = thumbnail(zf.read(member), 112)
            except Exception:  # noqa: BLE001 - skip unreadable photos in the preview
                continue
            out.append({"file": member, "label": label, "thumbnail": data_uri(jpeg)})
    return out


def attach_images(session: Session, params: dict[str, Any]) -> dict[str, Any]:
    """Point a crop-health job at a registered archive; a client-supplied ``images`` is always replaced."""
    params = {**params, "images": None}
    image_dataset_id = params.get("image_dataset_id")
    if not image_dataset_id:
        raise HTTPException(422, "Choose a registered collection of leaf images")
    d = _get(session, image_dataset_id)
    path = archive_path(d)
    if not path.is_file():
        raise HTTPException(410, "The archive is missing from the data folder")
    params["images"] = {
        "image_dataset_id": d.id,
        "name": d.name,
        "path": str(path),
        "origin": d.origin if d.origin in ("real", "synthetic", "derived") else "real",
        "sha256": d.sha256,
    }
    return params


@router.post("/ml/models/{model_id}/diagnose", response_model=DiagnoseOut)
async def diagnose(
    model_id: str,
    files: list[UploadFile] = File(...),
    session: Session = Depends(get_session),
    _: User = Depends(require("job:run")),
) -> dict[str, Any]:
    from smartagri_api.routers.ml import trained_image_model

    m = session.get(MlModel, model_id)
    if m is None:
        raise HTTPException(404, "Model version not found")
    if not m.image_dataset_id:
        raise HTTPException(422, "This model works on table rows; use predict instead")
    if len(files) > MAX_DIAGNOSE_FILES:
        raise HTTPException(413, f"Up to {MAX_DIAGNOSE_FILES} photos at once")
    images = []
    for f in files:
        data = await f.read()
        if len(data) > MAX_DIAGNOSE_BYTES:
            raise HTTPException(413, f"{f.filename}: photos up to 20 MB are accepted")
        images.append((Path(f.filename or "photo").name, data))
    d = session.get(ImageDataset, m.image_dataset_id)
    trained = await run_in_threadpool(trained_image_model, session, m)
    results = await run_in_threadpool(trained.diagnose, images, dict(d.advice or {}) if d else {})
    return {
        "model_id": m.id,
        "model_name": m.model_name,
        "data_origin": m.data_origin,
        "results": results,
        "note": (
            f"{m.model_name} re-trained on {trained.photos} photos. Its expected accuracy is the cross-validated "
            "estimate saved with the version, and only for photos like the training photos (same crop, camera, "
            "background and lighting). This is decision support, not a laboratory diagnosis."
        ),
    }
