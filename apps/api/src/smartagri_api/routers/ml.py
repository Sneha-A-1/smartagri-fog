"""Saved model versions from ML lab runs, and predictions with them.

A version records what is needed to re-train the model exactly (dataset SHA-256, lab parameters, seed, model key)
rather than a pickled model: loading pickles can run arbitrary code, and re-training proves reproducibility.
Re-trained models are kept in a small in-memory cache, so only the first prediction after a restart waits.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from smartagri_core.data.tables import MAX_BYTES, TableError, _missing, read_table
from smartagri_core.ml.lab import MlLabParams, TrainedModel, train_final
from smartagri_core.vision.lab import CropHealthParams, TrainedImageModel, train_final_images
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from smartagri_api.config import Settings, get_settings
from smartagri_api.db import get_session
from smartagri_api.deps import audit, require
from smartagri_api.models import Dataset, ImageDataset, Job, MlModel, User
from smartagri_api.routers.jobs import attach_dataset, read_result

router = APIRouter(tags=["ml"])

ML_LAB = "analysis:ml_lab"
CROP_HEALTH = "analysis:crop_health"
MAX_PREDICT_ROWS = 10_000
_CACHE: OrderedDict[str, TrainedModel | TrainedImageModel] = OrderedDict()
_CACHE_SIZE = 3
_LOCK = threading.Lock()


class MlModelCreate(BaseModel):
    job_id: str
    model_key: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=200)
    description: str = ""


class MlModelOut(BaseModel):
    id: str
    name: str
    version: int
    description: str
    model_key: str
    model_name: str
    task: str
    target: str
    features: list[str]
    classes: list[str]
    metrics: dict[str, Any]
    params: dict[str, Any]
    data_origin: str
    input: Literal["table", "images"]
    dataset_id: str | None
    image_dataset_id: str | None
    dataset_name: str | None
    dataset_sha256: str
    dataset_available: bool
    job_id: str | None
    created_at: datetime


class PredictIn(BaseModel):
    rows: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_PREDICT_ROWS)


class PredictOut(BaseModel):
    model_id: str
    task: str
    target: str
    data_origin: str
    predictions: list[dict[str, Any]]
    warnings: list[str]
    note: str


def _source(session: Session, m: MlModel) -> Dataset | ImageDataset | None:
    if m.image_dataset_id:
        return session.get(ImageDataset, m.image_dataset_id)
    return session.get(Dataset, m.dataset_id) if m.dataset_id else None


def _out(m: MlModel, session: Session) -> dict[str, Any]:
    d = _source(session, m)
    return {
        "id": m.id,
        "name": m.name,
        "version": m.version,
        "description": m.description,
        "model_key": m.model_key,
        "model_name": m.model_name,
        "task": m.task,
        "target": m.target,
        "features": list(m.features or []),
        "classes": [str(c) for c in m.classes or []],
        "metrics": dict(m.metrics or {}),
        "params": dict(m.params or {}),
        "data_origin": m.data_origin,
        "input": "images" if m.image_dataset_id else "table",
        "dataset_id": m.dataset_id,
        "image_dataset_id": m.image_dataset_id,
        "dataset_name": d.name if d else None,
        "dataset_sha256": m.dataset_sha256,
        "dataset_available": d is not None and d.sha256 == m.dataset_sha256,
        "job_id": m.job_id,
        "created_at": m.created_at,
    }


@router.get("/ml/models", response_model=list[MlModelOut])
def list_models(
    session: Session = Depends(get_session), _: User = Depends(require("job:read"))
) -> list[dict[str, Any]]:
    rows = session.scalars(select(MlModel).order_by(MlModel.name, MlModel.version.desc()))
    return [_out(m, session) for m in rows]


@router.post("/ml/models", response_model=MlModelOut, status_code=201)
def save_model(
    body: MlModelCreate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    user: User = Depends(require("job:run")),
) -> dict[str, Any]:
    job = session.get(Job, body.job_id)
    if job is None or job.plugin_id not in (ML_LAB, CROP_HEALTH):
        raise HTTPException(404, "ML lab or crop-health run not found")
    if job.status != "succeeded":
        raise HTTPException(409, "Only a finished ML lab run can be saved as a model version")
    result = read_result(job, settings)
    models = {m["key"]: m for m in result.get("models", [])}
    if body.model_key not in models:
        raise HTTPException(422, f"{body.model_key} was not part of this run")
    name = body.name.strip()
    latest = session.scalar(select(func.max(MlModel.version)).where(MlModel.name == name)) or 0
    images = job.plugin_id == CROP_HEALTH
    params = {k: v for k, v in dict(job.params or {}).items() if k not in ("source", "images")}
    params["reference"] = None  # irrelevant when re-training one model
    m = MlModel(
        name=name,
        version=latest + 1,
        description=body.description,
        model_key=body.model_key,
        model_name=models[body.model_key]["name"],
        task=result["task"],
        target=result["target"],
        features=list(result.get("data", {}).get("columns", [])),
        params=params,
        metrics=result["table"][body.model_key],
        classes=list(result.get("classes", [])),
        dataset_sha256=result.get("dataset", {}).get("sha256", ""),
        data_origin=str(result.get("data_origin", "real")),
        dataset_id=None if images else params.get("dataset_id"),
        image_dataset_id=params.get("image_dataset_id") if images else None,
        job_id=job.id,
        project_id=job.project_id,
        created_by=user.id,
    )
    session.add(m)
    session.flush()
    audit(session, user, "ml_model.save", "ml_model", m.id, name=name, version=m.version, model=body.model_key)
    session.commit()
    return _out(m, session)


def _get(session: Session, model_id: str) -> MlModel:
    m = session.get(MlModel, model_id)
    if m is None:
        raise HTTPException(404, "Model version not found")
    return m


@router.get("/ml/models/{model_id}", response_model=MlModelOut)
def get_model(
    model_id: str, session: Session = Depends(get_session), _: User = Depends(require("job:read"))
) -> dict[str, Any]:
    return _out(_get(session, model_id), session)


@router.delete("/ml/models/{model_id}", status_code=204)
def delete_model(
    model_id: str, session: Session = Depends(get_session), user: User = Depends(require("job:run"))
) -> None:
    m = _get(session, model_id)
    audit(session, user, "ml_model.delete", "ml_model", m.id, name=m.name, version=m.version)
    session.delete(m)
    session.commit()
    with _LOCK:
        _CACHE.pop(model_id, None)


def _cached(model_id: str) -> TrainedModel | TrainedImageModel | None:
    with _LOCK:
        if model_id in _CACHE:
            _CACHE.move_to_end(model_id)
            return _CACHE[model_id]
    return None


def _remember(model_id: str, trained: TrainedModel | TrainedImageModel) -> None:
    with _LOCK:
        _CACHE[model_id] = trained
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)


def trained_image_model(session: Session, m: MlModel) -> TrainedImageModel:
    """Re-train (or reuse) a crop-health model version for diagnosis."""
    from smartagri_api.routers.crop_health import attach_images

    hit = _cached(m.id)
    if isinstance(hit, TrainedImageModel):
        return hit
    d = session.get(ImageDataset, m.image_dataset_id) if m.image_dataset_id else None
    if d is None:
        raise HTTPException(
            409, "The photo collection this model was trained on has been deleted, so it cannot be re-trained"
        )
    if d.sha256 != m.dataset_sha256:
        raise HTTPException(409, "The photo collection has changed since this model was trained")
    params = attach_images(session, {**m.params, "image_dataset_id": d.id})
    try:
        trained = train_final_images(CropHealthParams.model_validate(params), m.model_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    _remember(m.id, trained)
    return trained


def _trained(session: Session, m: MlModel) -> TrainedModel:
    if m.image_dataset_id:
        raise HTTPException(422, "This model works on leaf photos; use diagnose (Crop health page) instead")
    hit = _cached(m.id)
    if isinstance(hit, TrainedModel):
        return hit
    d = session.get(Dataset, m.dataset_id) if m.dataset_id else None
    if d is None:
        raise HTTPException(409, "The dataset this model was trained on has been deleted, so it cannot be re-trained")
    if d.sha256 != m.dataset_sha256:
        raise HTTPException(409, "The dataset has changed since this model was trained")
    params = attach_dataset(session, {**m.params, "dataset_id": d.id})
    try:
        trained = train_final(MlLabParams.model_validate(params), m.model_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    _remember(m.id, trained)
    return trained


def _predict(session: Session, m: MlModel, rows: list[dict[str, Any]]) -> dict[str, Any]:
    trained = _trained(session, m)
    out = trained.predict(rows)
    return {
        "model_id": m.id,
        "task": m.task,
        "target": m.target,
        "data_origin": m.data_origin,
        "note": (
            f"{m.model_name} re-trained on all {trained.rows} usable rows of the dataset with seed "
            f"{m.params.get('seed')}. Its expected accuracy is the cross-validated estimate saved with the version, "
            "and only for rows like the training data."
        ),
        **out,
    }


@router.post("/ml/models/{model_id}/predict", response_model=PredictOut)
def predict(
    model_id: str,
    body: PredictIn,
    session: Session = Depends(get_session),
    _: User = Depends(require("job:run")),
) -> dict[str, Any]:
    return _predict(session, _get(session, model_id), body.rows)


class ExplainIn(BaseModel):
    row: dict[str, Any]
    target_class: str | None = Field(None, alias="class")

    model_config = {"populate_by_name": True}


class ExplainOut(BaseModel):
    model_id: str
    explained: str
    target_class: str | None
    base: float
    value: float
    contributions: list[dict[str, Any]]
    method: str
    background_rows: int
    residual: float
    warnings: list[str]
    note: str


@router.post("/ml/models/{model_id}/explain", response_model=ExplainOut)
def explain(
    model_id: str,
    body: ExplainIn,
    session: Session = Depends(get_session),
    _: User = Depends(require("job:run")),
) -> dict[str, Any]:
    """Why one row got its prediction: Shapley contributions of each input (exact for up to 10 inputs)."""
    m = _get(session, model_id)
    trained = _trained(session, m)
    if body.target_class and body.target_class not in [str(c) for c in m.classes]:
        raise HTTPException(422, f"Not a class of this model: {body.target_class}")
    try:
        out = trained.explain(body.row, body.target_class)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    out["target_class"] = out.pop("class")
    return {"model_id": m.id, **out}


@router.post("/ml/models/{model_id}/predict-file", response_model=PredictOut)
async def predict_file(
    model_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    _: User = Depends(require("job:run")),
) -> dict[str, Any]:
    m = _get(session, model_id)
    content = await file.read()
    if len(content) > MAX_BYTES:
        raise HTTPException(413, f"Files up to {MAX_BYTES // 1024 // 1024} MB are accepted")
    try:
        table = read_table(content, Path(file.filename or "rows.csv").name)
    except TableError as exc:
        raise HTTPException(422, str(exc)) from None
    if len(table.rows) > MAX_PREDICT_ROWS:
        raise HTTPException(413, f"Up to {MAX_PREDICT_ROWS} rows can be predicted at once")
    if not table.rows:
        raise HTTPException(422, "The file has no rows")
    rows = [{c: (None if _missing(v) else v) for c, v in zip(table.columns, r, strict=False)} for r in table.rows]
    return await run_in_threadpool(_predict, session, m, rows)
