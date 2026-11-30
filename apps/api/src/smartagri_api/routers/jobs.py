from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from smartagri_core import get_registry
from smartagri_core.registry import PluginNotFoundError
from sqlalchemy import select
from sqlalchemy.orm import Session

from smartagri_api.config import Settings, get_settings
from smartagri_api.db import get_session
from smartagri_api.deps import audit, require
from smartagri_api.jobs.runner import FINAL_STATES, JobRunner, job_to_dict
from smartagri_api.models import Dataset, Job, Project, User
from smartagri_api.schemas import JobCreate, JobOut

router = APIRouter(tags=["jobs"])


def get_runner(request: Request) -> JobRunner:
    return request.app.state.job_runner


def _reads_dataset(spec: Any) -> bool:
    fields = spec.params_model.model_fields
    return "dataset_id" in fields and "source" in fields


def _reads_images(spec: Any) -> bool:
    fields = spec.params_model.model_fields
    return "image_dataset_id" in fields and "images" in fields


def _reads_scenes(spec: Any) -> bool:
    fields = spec.params_model.model_fields
    return "scene_ids" in fields and "scenes" in fields


def attach_dataset(session: Session, params: dict[str, Any]) -> dict[str, Any]:
    """Point an analysis at a registered dataset's file. A client-supplied ``source`` is always replaced, so a
    browser can never make a job read an arbitrary file on the server."""
    from smartagri_api.routers.datasets import dataset_dir

    params = {**params, "source": None}
    dataset_id = params.get("dataset_id")
    if not dataset_id:
        raise HTTPException(422, "Choose a registered dataset (Data acquisition page)")
    d = session.get(Dataset, dataset_id)
    if d is None:
        raise HTTPException(404, "Dataset not found")
    path = dataset_dir(d.id) / d.filename
    if not path.is_file():
        raise HTTPException(410, "The dataset's file is missing from the data folder")
    params["source"] = {
        "dataset_id": d.id,
        "name": d.name,
        "path": str(path),
        "sheet": d.sheet,
        "origin": d.origin if d.origin in ("real", "synthetic", "derived") else "real",
        "sha256": d.sha256,
    }
    return params


@router.post("/jobs", response_model=JobOut, status_code=201)
def create_job(
    body: JobCreate,
    session: Session = Depends(get_session),
    runner: JobRunner = Depends(get_runner),
    user: User = Depends(require("job:run")),
) -> dict[str, Any]:
    try:
        spec = get_registry().get(body.plugin_id)
    except PluginNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None
    if not spec.runnable:
        raise HTTPException(
            409,
            f"{spec.name} is '{spec.status}' and cannot be run"
            + (f" (scheduled for Phase {spec.phase})" if spec.phase is not None else ""),
        )
    if not spec.startable:
        raise HTTPException(
            409, f"{spec.name} is a building block used inside simulations and experiments, not a job on its own"
        )
    try:
        params = spec.validate_params(body.params).model_dump(mode="json")
        if _reads_dataset(spec):
            params = spec.validate_params(attach_dataset(session, params)).model_dump(mode="json")
        if _reads_images(spec):
            from smartagri_api.routers.crop_health import attach_images

            params = spec.validate_params(attach_images(session, params)).model_dump(mode="json")
        if _reads_scenes(spec):
            from smartagri_api.routers.remote_sensing import attach_scenes

            params = spec.validate_params(attach_scenes(session, params)).model_dump(mode="json")
    except ValidationError as exc:
        raise HTTPException(422, [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]) from None
    if body.project_id and session.get(Project, body.project_id) is None:
        raise HTTPException(404, "Project not found")

    job = Job(
        plugin_id=spec.id,
        params=params,
        project_id=body.project_id,
        created_by=user.id,
        message="Waiting for a free worker",
    )
    session.add(job)
    session.flush()
    audit(session, user, "job.create", "job", job.id, plugin_id=spec.id)
    session.commit()
    runner.submit(job.id, spec.id, params)
    return job_to_dict(job)


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(
    limit: int = 50, session: Session = Depends(get_session), _: User = Depends(require("job:read"))
) -> list[dict[str, Any]]:
    jobs = session.scalars(select(Job).order_by(Job.created_at.desc()).limit(min(limit, 500)))
    return [job_to_dict(j) for j in jobs]


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(
    job_id: str, session: Session = Depends(get_session), _: User = Depends(require("job:read"))
) -> dict[str, Any]:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job_to_dict(job)


@router.get("/jobs/{job_id}/result")
def get_job_result(
    job_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    _: User = Depends(require("job:read")),
) -> Any:
    return read_result(session.get(Job, job_id), settings)


def read_result(job: Job | None, settings: Settings) -> Any:
    """Load a finished job's result file, refusing paths outside the results folder."""
    if job is None or job.result_path is None:
        raise HTTPException(404, "No result for this job")
    path = Path(job.result_path).resolve()
    if not path.is_relative_to(settings.resolved_results_dir) or not path.exists():
        raise HTTPException(404, "Result file is missing (was the results folder moved?)")
    return json.loads(path.read_text(encoding="utf-8"))


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(
    job_id: str,
    session: Session = Depends(get_session),
    runner: JobRunner = Depends(get_runner),
    user: User = Depends(require("job:run")),
) -> dict[str, Any]:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    if job.status in FINAL_STATES:
        raise HTTPException(409, f"Job already {job.status}")
    runner.cancel(job_id)
    audit(session, user, "job.cancel", "job", job_id)
    session.commit()
    return job_to_dict(job)


@router.websocket("/ws/jobs")
async def jobs_ws(websocket: WebSocket) -> None:
    """Live job events: ``job.progress`` and ``job.finished`` messages as JSON."""
    await websocket.accept()
    hub = websocket.app.state.job_hub
    q = hub.subscribe()

    async def forward() -> None:
        while True:
            await websocket.send_json(await q.get())

    sender = asyncio.create_task(forward())
    try:
        # Keep reading so a closed tab or a server shutdown is noticed straight away; otherwise
        # this handler would wait forever on the queue and block Ctrl+C.
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass
    except (WebSocketDisconnect, RuntimeError, asyncio.CancelledError):
        pass
    finally:
        sender.cancel()
        hub.unsubscribe(q)
