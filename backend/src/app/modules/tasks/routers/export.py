from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks
from fastapi.responses import StreamingResponse
from sqlmodel import SQLModel

from src.app.core.exceptions import ConflictException
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_session
from src.app.deps.users import RequesterIntegrationUser
from src.app.modules.tasks.models.ExportJob import ExportJobRead
from src.app.modules.tasks.services.export import (
    fetch_campaign_export_bundle,
    fetch_task_export_bundle,
)
from src.app.modules.tasks.services.export_jobs import (
    create_campaign_export_job,
    create_task_export_job,
    get_user_export_job,
    list_user_export_jobs,
    mark_assignments_downloaded,
    mark_export_job_downloaded,
    retry_user_export_job,
)

router = APIRouter(prefix="/export", tags=["exports"])


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class ExportJobCreateRequest(SQLModel):
    new_only: bool = False


@router.get("/campaign/{campaign_id}", response_model=dict)
async def get_campaign_export(
    campaign_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
    background_tasks: BackgroundTasks,
    new_only: bool = False,
):
    payload, assignment_ids, _ = await fetch_campaign_export_bundle(
        session,
        campaign_id,
        user.user_id,
        new_only,
    )
    background_tasks.add_task(
        mark_assignments_downloaded,
        [str(assignment_id) for assignment_id in assignment_ids],
    )
    return payload


@router.get("/task/{task_id}", response_model=dict)
async def get_task_export(
    task_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
    background_tasks: BackgroundTasks,
    new_only: bool = False,
):
    payload, assignment_ids, _ = await fetch_task_export_bundle(
        session,
        task_id,
        user.user_id,
        new_only,
    )
    background_tasks.add_task(
        mark_assignments_downloaded,
        [str(assignment_id) for assignment_id in assignment_ids],
    )
    return payload


@router.post(
    "/campaign/{campaign_id}/zip", response_model=ExportJobRead, status_code=202
)
async def create_campaign_zip_export(
    campaign_id: UUID,
    body: ExportJobCreateRequest,
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await create_campaign_export_job(
        session,
        campaign_id,
        user.user_id,
        body.new_only,
    )


@router.post("/task/{task_id}/zip", response_model=ExportJobRead, status_code=202)
async def create_task_zip_export(
    task_id: UUID,
    body: ExportJobCreateRequest,
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await create_task_export_job(
        session,
        task_id,
        user.user_id,
        body.new_only,
    )


@router.get("/jobs", response_model=list[ExportJobRead])
async def get_export_jobs(
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await list_user_export_jobs(session, user.user_id)


@router.get("/jobs/{job_id}", response_model=ExportJobRead)
async def get_export_job(
    job_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await get_user_export_job(session, job_id, user.user_id)


@router.post("/jobs/{job_id}/retry", response_model=ExportJobRead, status_code=202)
async def retry_export_job(
    job_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await retry_user_export_job(session, job_id, user.user_id)


@router.get("/jobs/{job_id}/download")
async def download_export_job(
    job_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
    background_tasks: BackgroundTasks,
):
    job = await get_user_export_job(session, job_id, user.user_id)
    if (
        job.status != "READY"
        or job.storage_path is None
        or job.expires_at is None
        or _as_utc(job.expires_at) <= datetime.now(timezone.utc)
    ):
        raise ConflictException("This export is not ready or has expired")

    background_tasks.add_task(mark_export_job_downloaded, job.id, user.user_id)
    headers = {
        "Content-Disposition": f'attachment; filename="annotio-export-{job.id}.zip"',
        "Cache-Control": "no-store",
    }
    if job.size_bytes is not None:
        headers["Content-Length"] = str(job.size_bytes)
    return StreamingResponse(
        object_storage.stream_download(job.storage_path),
        media_type="application/zip",
        headers=headers,
        background=background_tasks,
    )
