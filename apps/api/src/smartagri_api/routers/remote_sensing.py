"""Satellite scenes: upload, download for a farm from Earth Search, preview, and the bundled Punjab sample."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from smartagri_core.rs.fetch import FetchError, download, get_item, search
from smartagri_core.rs.fields import FieldShape, bbox_of
from smartagri_core.rs.scene import SceneError, inspect_scene
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from smartagri_api.config import get_settings
from smartagri_api.db import get_session
from smartagri_api.deps import audit, require
from smartagri_api.models import Farm, FarmField, Project, SatelliteScene, User

router = APIRouter(tags=["remote sensing"])

Origin = Literal["real", "synthetic", "derived"]
MAX_SCENE_BYTES = 2 * 1024 * 1024 * 1024  # a full SAFE product is about 1 GB
MAX_FETCH = 8
SAMPLE_DIR = Path(__file__).resolve().parents[5] / "docs" / "data" / "samples" / "sentinel2-punjab"


class SceneOut(BaseModel):
    id: str
    name: str
    description: str
    filename: str
    size_bytes: int
    sha256: str
    origin: str
    source_note: str
    acquired_on: date | None
    sensor: str
    kind: str
    bands: list[str]
    band_order: list[str] | None
    crs: str
    bounds: list[float]
    width: int
    height: int
    resolution_m: float
    cloud_pct: float | None
    meta: dict[str, Any]
    farm_id: str | None
    created_at: str


class ScenePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    origin: Origin | None = None
    source_note: str | None = None
    acquired_on: date | None = None
    farm_id: str | None = None


class SearchItem(BaseModel):
    id: str
    date: str
    datetime: str
    tile_cloud_pct: float
    platform: str
    processing_baseline: str
    covers_area: bool
    downloaded: bool


class SearchOut(BaseModel):
    bbox: list[float]
    area_km2: float
    items: list[SearchItem]
    note: str


class FetchBody(BaseModel):
    farm_id: str
    item_ids: list[str] = Field(..., min_length=1, max_length=MAX_FETCH)
    margin_m: float = Field(100.0, ge=0, le=2000)


class PreviewOut(BaseModel):
    image: str | None
    outlines: list[dict[str, Any]]
    note: str


class SampleOut(BaseModel):
    farm_id: str
    scenes: list[SceneOut]
    created: bool
    note: str


def scene_dir(scene_id: str) -> Path:
    return get_settings().data_dir.resolve() / "satellite_scenes" / scene_id


def scene_path(s: SatelliteScene) -> Path:
    return scene_dir(s.id) / s.filename


def _out(s: SatelliteScene) -> dict[str, Any]:
    return {
        **{c: getattr(s, c) for c in SceneOut.model_fields if c not in ("created_at", "bands", "bounds", "meta")},
        "bands": list(s.bands or []),
        "bounds": list(s.bounds or []),
        "meta": dict(s.meta or {}),
        "created_at": s.created_at.isoformat(),
    }


def _get(session: Session, scene_id: str) -> SatelliteScene:
    s = session.get(SatelliteScene, scene_id)
    if s is None:
        raise HTTPException(404, "Scene not found")
    return s


def _fill(s: SatelliteScene, path: Path, band_order: list[str] | None, acquired: str | None) -> None:
    """Inspect the file and record its bands, grid and date on the row."""
    info = inspect_scene(path, band_order, acquired)
    s.kind = info.kind
    s.bands = sorted(info.bands)
    s.crs = info.crs
    s.bounds = [round(v, 6) for v in info.bounds_lonlat]
    s.width, s.height = info.width, info.height
    s.resolution_m = info.resolution_m
    s.sensor = info.sensor
    s.meta = info.meta
    s.cloud_pct = info.meta.get("area_cloud_pct")
    if info.acquired and not s.acquired_on:
        try:
            s.acquired_on = date.fromisoformat(info.acquired[:10])
        except ValueError:
            s.acquired_on = None


def _fields(session: Session, farm_id: str) -> list[FieldShape]:
    rows = session.scalars(select(FarmField).where(FarmField.farm_id == farm_id).order_by(FarmField.name)).all()
    return [
        FieldShape(
            id=f.id,
            name=f.name,
            boundary=f.boundary,
            crop=f.crop,
            sowing_date=f.sowing_date.isoformat() if f.sowing_date else None,
            stages=f.stages,
            area_ha=f.area_ha,
        )
        for f in rows
        if f.boundary and len(f.boundary) >= 3
    ]


def _farm_bbox(session: Session, farm: Farm, margin_m: float) -> tuple[float, float, float, float]:
    shapes = _fields(session, farm.id)
    if shapes:
        return bbox_of(shapes, margin_m)
    pt = FieldShape(
        id="farm",
        name=farm.name,
        boundary=[[farm.longitude, farm.latitude]] * 3,
    )
    return bbox_of([pt], max(margin_m, 500.0))  # no fields drawn yet: 1 km around the farm's location


@router.get("/satellite-scenes", response_model=list[SceneOut])
def list_scenes(
    farm_id: str | None = None,
    session: Session = Depends(get_session),
    _: User = Depends(require("project:read")),
) -> list[dict[str, Any]]:
    q = select(SatelliteScene).order_by(SatelliteScene.acquired_on.desc().nullslast(), SatelliteScene.created_at.desc())
    if farm_id:
        q = q.where(SatelliteScene.farm_id == farm_id)
    return [_out(s) for s in session.scalars(q)]


@router.post("/satellite-scenes", response_model=SceneOut, status_code=201)
async def upload_scene(
    file: UploadFile = File(...),
    name: str = Form(""),
    origin: Origin = Form("real"),
    source_note: str = Form(""),
    description: str = Form(""),
    acquired_on: str = Form(""),
    band_order: str = Form(""),
    farm_id: str | None = Form(None),
    project_id: str | None = Form(None),
    session: Session = Depends(get_session),
    user: User = Depends(require("project:write")),
) -> dict[str, Any]:
    filename = Path(file.filename or "scene.zip").name
    if not filename.lower().endswith((".zip", ".tif", ".tiff")):
        raise HTTPException(422, "Upload a ZIP of band files or one GeoTIFF (.tif)")
    if project_id and session.get(Project, project_id) is None:
        raise HTTPException(404, "Project not found")
    if farm_id and session.get(Farm, farm_id) is None:
        raise HTTPException(404, "Farm not found")
    order = [b.strip().upper() for b in band_order.split(",") if b.strip()] or None
    day = acquired_on.strip() or None
    if day:
        try:
            date.fromisoformat(day)
        except ValueError:
            raise HTTPException(422, "The acquisition date must be YYYY-MM-DD") from None
    s = SatelliteScene(
        name=name.strip() or Path(filename).stem,
        description=description,
        filename=filename,
        origin=origin,
        source_note=source_note,
        acquired_on=date.fromisoformat(day) if day else None,
        band_order=order,
        farm_id=farm_id,
        project_id=project_id,
        created_by=user.id,
    )
    session.add(s)
    session.flush()
    folder = scene_dir(s.id)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    digest = hashlib.sha256()
    size = 0
    try:
        with target.open("wb") as fh:  # stream to disk: SAFE products are large
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > MAX_SCENE_BYTES:
                    raise HTTPException(413, "Scenes up to 2 GB are accepted; crop the area or upload fewer bands")
                digest.update(chunk)
                fh.write(chunk)
        await run_in_threadpool(_fill, s, target, order, day)
    except SceneError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        session.rollback()
        raise HTTPException(422, str(exc)) from None
    except HTTPException:
        shutil.rmtree(folder, ignore_errors=True)
        session.rollback()
        raise
    s.size_bytes = size
    s.sha256 = digest.hexdigest()
    audit(session, user, "satellite_scene.upload", "satellite_scene", s.id, file=filename)
    session.commit()
    return _out(s)


@router.get("/satellite-scenes/search", response_model=SearchOut)
async def search_scenes(
    farm_id: str,
    start: date,
    end: date,
    max_cloud_pct: float = 30.0,
    margin_m: float = 100.0,
    session: Session = Depends(get_session),
    _: User = Depends(require("project:read")),
) -> dict[str, Any]:
    from smartagri_core.rs.fetch import bbox_area_km2

    farm = session.get(Farm, farm_id)
    if farm is None:
        raise HTTPException(404, "Farm not found")
    if end < start:
        raise HTTPException(422, "The end date is before the start date")
    if (end - start).days > 400:
        raise HTTPException(422, "Search at most about one year at a time")
    bbox = _farm_bbox(session, farm, margin_m)
    try:
        items = await run_in_threadpool(search, bbox, start.isoformat(), end.isoformat(), max_cloud_pct)
    except FetchError as exc:
        raise HTTPException(502, str(exc)) from None
    have = {
        (s.meta or {}).get("item_id")
        for s in session.scalars(select(SatelliteScene).where(SatelliteScene.farm_id == farm_id))
    }
    return {
        "bbox": list(bbox),
        "area_km2": round(bbox_area_km2(bbox), 3),
        "items": [{**it.summary(), "downloaded": it.id in have} for it in items],
        "note": (
            "Cloud cover is for the whole 110 km tile; the cloud over your farm is measured after download from the "
            "scene classification layer. Sentinel-2 L2A from Earth Search (Element 84) on AWS Open Data."
        ),
    }


@router.post("/satellite-scenes/fetch", response_model=list[SceneOut], status_code=201)
async def fetch_scenes(
    body: FetchBody,
    session: Session = Depends(get_session),
    user: User = Depends(require("project:write")),
) -> list[dict[str, Any]]:
    farm = session.get(Farm, body.farm_id)
    if farm is None:
        raise HTTPException(404, "Farm not found")
    bbox = _farm_bbox(session, farm, body.margin_m)
    out = []
    for item_id in dict.fromkeys(body.item_ids):
        try:
            item = await run_in_threadpool(get_item, item_id, bbox)
        except FetchError as exc:
            raise HTTPException(502, str(exc)) from None
        s = SatelliteScene(
            name=f"Sentinel-2 {item.datetime[:10]} ({farm.name})"[:200],
            filename=f"S2_{item.datetime[:10]}.zip",
            origin="real",
            farm_id=farm.id,
            project_id=farm.project_id,
            created_by=user.id,
        )
        session.add(s)
        session.flush()
        folder = scene_dir(s.id)
        try:
            meta = await run_in_threadpool(download, item, bbox, folder / s.filename)
            await run_in_threadpool(_fill, s, folder / s.filename, None, None)
        except (FetchError, SceneError) as exc:
            shutil.rmtree(folder, ignore_errors=True)
            session.rollback()
            raise HTTPException(502, f"{item_id}: {exc}") from None
        data = (folder / s.filename).read_bytes()
        s.size_bytes = len(data)
        s.sha256 = hashlib.sha256(data).hexdigest()
        s.source_note = f"{meta['licence']} Item {item.id}."
        audit(session, user, "satellite_scene.fetch", "satellite_scene", s.id, item=item.id, farm=farm.id)
        session.commit()
        out.append(_out(s))
    return out


@router.post("/satellite-scenes/sample", response_model=SampleOut, status_code=201)
def load_sample(
    session: Session = Depends(get_session), user: User = Depends(require("project:write"))
) -> dict[str, Any]:
    """Create the sample farm (five blocks near Sangrur, Punjab) and register the seven bundled real scenes."""
    from smartagri_api.routers.agro import polygon_area_ha

    doc_path = SAMPLE_DIR / "blocks.json"
    if not doc_path.is_file():
        raise HTTPException(410, "The sample files are missing from docs/data/samples/sentinel2-punjab")
    doc = json.loads(doc_path.read_text())
    farm = session.scalars(select(Farm).where(Farm.name == doc["farm"]["name"])).first()
    created = farm is None
    if farm is None:
        farm = Farm(**doc["farm"], created_by=user.id)
        session.add(farm)
        session.flush()
        for f in doc["fields"]:
            session.add(
                FarmField(
                    farm_id=farm.id,
                    name=f["name"],
                    boundary=f["boundary"],
                    area_ha=polygon_area_ha(f["boundary"]),
                    crop=f["crop"],
                    sowing_date=date.fromisoformat(f["sowing_date"]),
                    notes=f"{doc['description']} {doc['assumptions']}",
                )
            )
    have = {s.sha256 for s in session.scalars(select(SatelliteScene).where(SatelliteScene.farm_id == farm.id))}
    scenes = []
    for src in sorted(SAMPLE_DIR.glob("S2_*.zip")):
        data = src.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest in have:
            continue
        s = SatelliteScene(
            name=f"Sample {src.stem.removeprefix('S2_')}",
            filename=src.name,
            origin="real",
            source_note=doc["licence"],
            description="Bundled sample: Sentinel-2 L2A crop over farmland near Sangrur, Punjab.",
            farm_id=farm.id,
            created_by=user.id,
            size_bytes=len(data),
            sha256=digest,
        )
        session.add(s)
        session.flush()
        scene_dir(s.id).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, scene_path(s))
        _fill(s, scene_path(s), None, None)
        scenes.append(s)
    audit(session, user, "satellite_scene.sample", "farm", farm.id, scenes=len(scenes))
    session.commit()
    all_scenes = session.scalars(
        select(SatelliteScene).where(SatelliteScene.farm_id == farm.id).order_by(SatelliteScene.acquired_on)
    ).all()
    return {
        "farm_id": farm.id,
        "scenes": [_out(s) for s in all_scenes],
        "created": created,
        "note": doc["assumptions"],
    }


@router.get("/satellite-scenes/{scene_id}", response_model=SceneOut)
def get_scene(
    scene_id: str, session: Session = Depends(get_session), _: User = Depends(require("project:read"))
) -> dict[str, Any]:
    return _out(_get(session, scene_id))


@router.patch("/satellite-scenes/{scene_id}", response_model=SceneOut)
def update_scene(
    scene_id: str,
    body: ScenePatch,
    session: Session = Depends(get_session),
    user: User = Depends(require("project:write")),
) -> dict[str, Any]:
    s = _get(session, scene_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("farm_id") and session.get(Farm, changes["farm_id"]) is None:
        raise HTTPException(404, "Farm not found")
    for k, v in changes.items():
        setattr(s, k, v)
    audit(session, user, "satellite_scene.update", "satellite_scene", s.id, fields=sorted(changes))
    session.commit()
    return _out(s)


@router.delete("/satellite-scenes/{scene_id}", status_code=204)
def delete_scene(
    scene_id: str, session: Session = Depends(get_session), user: User = Depends(require("project:write"))
) -> Response:
    s = _get(session, scene_id)
    shutil.rmtree(scene_dir(s.id), ignore_errors=True)
    session.delete(s)
    audit(session, user, "satellite_scene.delete", "satellite_scene", scene_id, name=s.name)
    session.commit()
    return Response(status_code=204)


@router.get("/satellite-scenes/{scene_id}/preview", response_model=PreviewOut)
async def preview(
    scene_id: str, session: Session = Depends(get_session), _: User = Depends(require("project:read"))
) -> dict[str, Any]:
    s = _get(session, scene_id)
    path = scene_path(s)
    if not path.is_file():
        raise HTTPException(410, "The scene's file is missing from the data folder")
    fields = _fields(session, s.farm_id) if s.farm_id else []

    def build() -> dict[str, Any]:
        from smartagri_core.rs import render
        from smartagri_core.rs.scene import read_scene

        info = inspect_scene(path, s.band_order, s.acquired_on.isoformat() if s.acquired_on else None)
        bands = [b for b in ("B02", "B03", "B04") if b in info.bands]
        r = read_scene(info, None, bands, "auto", max_pixels=300_000)
        return {
            "image": render.true_colour(r.bands, r.valid(False)),
            "outlines": render.outlines(fields, r.crs, r.transform, r.shape),
            "note": "True colour (red, green, blue bands), contrast stretched." if len(bands) == 3 else "",
        }

    try:
        return await run_in_threadpool(build)
    except SceneError as exc:
        raise HTTPException(422, str(exc)) from None


def attach_scenes(session: Session, params: dict[str, Any]) -> dict[str, Any]:
    """Point a remote-sensing job at registered scenes and the farm's fields; client-supplied paths are replaced."""
    params = {**params, "scenes": None}
    ids = list(dict.fromkeys(params.get("scene_ids") or []))
    if not ids:
        raise HTTPException(422, "Choose at least one satellite scene")
    scenes = []
    for sid in ids:
        s = _get(session, sid)
        path = scene_path(s)
        if not path.is_file():
            raise HTTPException(410, f"{s.name}: the file is missing from the data folder")
        scenes.append(
            {
                "scene_id": s.id,
                "name": s.name,
                "path": str(path),
                "acquired": s.acquired_on.isoformat() if s.acquired_on else None,
                "origin": s.origin if s.origin in ("real", "synthetic", "derived") else "real",
                "sha256": s.sha256,
                "band_order": s.band_order,
            }
        )
    params["scenes"] = scenes
    if params.get("farm_id"):
        if session.get(Farm, params["farm_id"]) is None:
            raise HTTPException(404, "Farm not found")
        shapes = _fields(session, params["farm_id"])
        if not shapes:
            raise HTTPException(422, "The farm has no fields with a boundary; draw them on the Farms page first")
        params["fields"] = [f.model_dump() for f in shapes]
    return params
