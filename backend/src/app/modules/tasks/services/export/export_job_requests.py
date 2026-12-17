from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID

from sqlalchemy import update
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import ConflictException
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_deps
from src.app.modules.tasks.models.ExportJob import ExportJob
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from backend.src.app.modules.tasks.services.export.export import (
    fetch_campaign_export_bundle,
    fetch_task_export_bundle,
)

from backend.src.app.modules.tasks.services.export.export_job_status import (
    EXPORT_STATUS_QUEUED,
    EXPORT_STATUS_PROCESSING,
    EXPORT_STATUS_READY,
    EXPORT_STATUS_EXPIRED,
)


async def _create_export_job(
    session: AsyncSession,
    user_id: UUID,
    assignment_ids: list[UUID],
    new_only: bool,
    *,
    task_id: UUID | None = None,
    campaign_id: UUID | None = None,
) -> ExportJob:
    if not assignment_ids:
        raise ConflictException("There are no accepted responses to export")
    job = ExportJob(
        user_id=user_id,
        task_id=task_id,
        campaign_id=campaign_id,
        new_only=new_only,
        assignment_ids_json=[str(assignment_id) for assignment_id in assignment_ids],
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


async def create_task_export_job(
    session: AsyncSession,
    task_id: UUID,
    user_id: UUID,
    new_only: bool,
) -> ExportJob:
    _, assignment_ids, _ = await fetch_task_export_bundle(
        session,
        task_id,
        user_id,
        new_only,
    )
    return await _create_export_job(
        session, user_id, assignment_ids, new_only, task_id=task_id
    )


async def create_campaign_export_job(
    session: AsyncSession,
    campaign_id: UUID,
    user_id: UUID,
    new_only: bool,
) -> ExportJob:
    _, assignment_ids, _ = await fetch_campaign_export_bundle(
        session,
        campaign_id,
        user_id,
        new_only,
    )
    return await _create_export_job(
        session, user_id, assignment_ids, new_only, campaign_id=campaign_id
    )


async def list_user_export_jobs(
    session: AsyncSession,
    user_id: UUID,
) -> list[ExportJob]:
    result = await session.exec(
        select(ExportJob)
        .where(ExportJob.user_id == user_id)
        .order_by(col(ExportJob.created_at).desc())
        .limit(100)
    )
    return list(result.all())


async def get_user_export_job(
    session: AsyncSession,
    job_id: UUID,
    user_id: UUID,
) -> ExportJob:
    result = await session.exec(
        select(ExportJob).where(
            ExportJob.id == job_id,
            ExportJob.user_id == user_id,
        )
    )
    job = result.one_or_none()
    if job is None:
        raise ConflictException("Export job not found")
    return job


async def retry_user_export_job(
    session: AsyncSession,
    job_id: UUID,
    user_id: UUID,
) -> ExportJob:
    job = await get_user_export_job(session, job_id, user_id)
    if job.status in {EXPORT_STATUS_QUEUED, EXPORT_STATUS_PROCESSING}:
        raise ConflictException("This export is already being prepared")
    if not job.assignment_ids_json:
        raise ConflictException("This export has no accepted responses")
    if job.storage_path:
        await object_storage.delete(job.storage_path)
    job.storage_path = None
    job.size_bytes = None
    job.expires_at = None
    job.downloaded_at = None
    job.progress_percentage = 0
    job.error_message = None
    job.status = EXPORT_STATUS_QUEUED
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


async def mark_assignments_downloaded(assignment_ids: list[str]) -> None:
    ids = [UUID(assignment_id) for assignment_id in assignment_ids]
    if not ids:
        return
    async with db_deps.AsyncSessionLocal() as session:
        await session.exec(
            update(TaskAssignment)
            .where(
                col(TaskAssignment.id).in_(ids),
                cast(Any, TaskAssignment.status) == TaskAssignmentStatus.ACCEPTED,
            )
            .values(downloaded=True)
        )
        await session.commit()


async def confirm_export_download(
    session: AsyncSession, job_id: UUID, user_id: UUID
) -> ExportJob:
    result = await session.exec(
        select(ExportJob)
        .where(ExportJob.id == job_id, ExportJob.user_id == user_id)
        .with_for_update()
    )
    job = result.one_or_none()
    if job is None:
        raise ConflictException("Export job not found")
    if job.status not in {EXPORT_STATUS_READY, EXPORT_STATUS_EXPIRED}:
        raise ConflictException("This export cannot be confirmed")
    if job.downloaded_at is None:
        job.downloaded_at = datetime.now(timezone.utc)
        session.add(job)
        await session.exec(
            update(TaskAssignment)
            .where(
                col(TaskAssignment.id).in_(
                    [UUID(assignment_id) for assignment_id in job.assignment_ids_json]
                ),
                cast(Any, TaskAssignment.status) == TaskAssignmentStatus.ACCEPTED,
            )
            .values(downloaded=True)
        )
        await session.commit()
        await session.refresh(job)
    return job
