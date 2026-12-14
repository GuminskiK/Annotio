import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID

from sqlalchemy import update
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import ConflictException
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_deps
from src.app.modules.tasks.models.ExportJob import ExportJob
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.services.export import (
    build_export_manifest,
    fetch_campaign_export_bundle,
    fetch_task_export_bundle,
)

logger = get_logger(__name__)
EXPORT_ARCHIVE_TTL_SECONDS = 60 * 60
EXPORT_STATUS_QUEUED = "QUEUED"
EXPORT_STATUS_PROCESSING = "PROCESSING"
EXPORT_STATUS_READY = "READY"
EXPORT_STATUS_DOWNLOADED = "DOWNLOADED"
EXPORT_STATUS_FAILED = "FAILED"
EXPORT_STATUS_EXPIRED = "EXPIRED"


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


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
    if not assignment_ids:
        raise ConflictException("There are no accepted responses to export")
    job = ExportJob(
        user_id=user_id,
        task_id=task_id,
        new_only=new_only,
        assignment_ids_json=[str(assignment_id) for assignment_id in assignment_ids],
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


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
    if not assignment_ids:
        raise ConflictException("There are no accepted responses to export")
    job = ExportJob(
        user_id=user_id,
        campaign_id=campaign_id,
        new_only=new_only,
        assignment_ids_json=[str(assignment_id) for assignment_id in assignment_ids],
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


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


async def mark_export_job_downloaded(job_id: UUID, user_id: UUID) -> None:
    async with db_deps.AsyncSessionLocal() as session:
        result = await session.exec(
            select(ExportJob)
            .where(
                ExportJob.id == job_id,
                ExportJob.user_id == user_id,
                ExportJob.status == EXPORT_STATUS_READY,
            )
            .with_for_update()
        )
        job = result.one_or_none()
        if job is None:
            return
        job.status = EXPORT_STATUS_DOWNLOADED
        job.downloaded_at = datetime.now(timezone.utc)
        job.progress_percentage = 100
        assignment_ids = list(job.assignment_ids_json)
        storage_path = job.storage_path
        session.add(job)
        await session.exec(
            update(TaskAssignment)
            .where(
                col(TaskAssignment.id).in_(
                    [UUID(assignment_id) for assignment_id in assignment_ids]
                ),
                cast(Any, TaskAssignment.status) == TaskAssignmentStatus.ACCEPTED,
            )
            .values(downloaded=True)
        )
        await session.commit()

    if storage_path:
        try:
            await object_storage.delete(storage_path)
            async with db_deps.AsyncSessionLocal() as session:
                result = await session.exec(
                    select(ExportJob).where(ExportJob.id == job_id)
                )
                current_job = result.one_or_none()
                if (
                    current_job is not None
                    and current_job.status == EXPORT_STATUS_DOWNLOADED
                ):
                    current_job.storage_path = None
                    session.add(current_job)
                    await session.commit()
        except Exception:
            logger.exception(
                "export_archive_delete_failed_after_download",
                export_job_id=str(job_id),
            )


async def _update_job(
    job_id: UUID,
    *,
    status: str | None = None,
    progress: int | None = None,
    storage_path: str | None = None,
    size_bytes: int | None = None,
    expires_at: datetime | None = None,
    error_message: str | None = None,
) -> None:
    async with db_deps.AsyncSessionLocal() as session:
        result = await session.exec(select(ExportJob).where(ExportJob.id == job_id))
        job = result.one_or_none()
        if job is None:
            return
        if status is not None:
            job.status = status
        if progress is not None:
            job.progress_percentage = max(0, min(progress, 100))
        if storage_path is not None:
            job.storage_path = storage_path
        if size_bytes is not None:
            job.size_bytes = size_bytes
        if expires_at is not None:
            job.expires_at = expires_at
        if error_message is not None:
            job.error_message = error_message[:1000]
        session.add(job)
        await session.commit()


async def _claim_queued_export_job() -> ExportJob | None:
    async with db_deps.AsyncSessionLocal() as session:
        result = await session.exec(
            select(ExportJob)
            .where(ExportJob.status == EXPORT_STATUS_QUEUED)
            .order_by(col(ExportJob.created_at))
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        job = result.one_or_none()
        if job is None:
            return None
        job.status = EXPORT_STATUS_PROCESSING
        job.progress_percentage = 1
        job.error_message = None
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job


async def process_next_export_job() -> bool:
    job = await _claim_queued_export_job()
    if job is None:
        return False

    job_id = job.id
    try:
        assignment_ids = [UUID(value) for value in job.assignment_ids_json]
        async with db_deps.AsyncSessionLocal() as session:
            manifest, files = await build_export_manifest(
                session,
                job.task_id,
                job.campaign_id,
                assignment_ids,
            )

        archive_path = f"exports/{job_id}.zip"
        await _update_job(job_id, progress=5, storage_path=archive_path)
        loop = asyncio.get_running_loop()
        progress_queue: asyncio.Queue[int] = asyncio.Queue()

        def enqueue_progress(value: int) -> None:
            loop.call_soon_threadsafe(progress_queue.put_nowait, value)

        archive_task = asyncio.create_task(
            object_storage.create_zip_archive(
                archive_path,
                manifest,
                files,
                enqueue_progress,
            )
        )
        while not archive_task.done():
            try:
                progress = await asyncio.wait_for(progress_queue.get(), timeout=0.5)
                await _update_job(job_id, progress=5 + round(progress * 0.9))
            except TimeoutError:
                continue
        size_bytes = await archive_task
        while not progress_queue.empty():
            progress = progress_queue.get_nowait()
            await _update_job(job_id, progress=5 + round(progress * 0.9))

        await _update_job(
            job_id,
            status=EXPORT_STATUS_READY,
            progress=100,
            storage_path=archive_path,
            size_bytes=size_bytes,
            expires_at=datetime.now(timezone.utc)
            + timedelta(seconds=EXPORT_ARCHIVE_TTL_SECONDS),
        )
        logger.info(
            "export_archive_ready",
            export_job_id=str(job_id),
            size_bytes=size_bytes,
        )
    except Exception:
        logger.exception("export_archive_generation_failed", export_job_id=str(job_id))
        await _update_job(
            job_id,
            status=EXPORT_STATUS_FAILED,
            error_message="Export generation failed. Please retry the export.",
        )
    return True


async def cleanup_expired_export_archives() -> None:
    now = datetime.now(timezone.utc)
    async with db_deps.AsyncSessionLocal() as session:
        result = await session.exec(
            select(ExportJob).where(
                cast(Any, ExportJob.storage_path).is_not(None),
                col(ExportJob.status).in_(
                    [
                        EXPORT_STATUS_READY,
                        EXPORT_STATUS_DOWNLOADED,
                        EXPORT_STATUS_FAILED,
                        EXPORT_STATUS_EXPIRED,
                    ]
                ),
            )
        )
        expired_jobs = [
            job
            for job in result.all()
            if job.status
            in {
                EXPORT_STATUS_DOWNLOADED,
                EXPORT_STATUS_FAILED,
                EXPORT_STATUS_EXPIRED,
            }
            or (job.expires_at is not None and _as_utc(job.expires_at) <= now)
        ]

    for job in expired_jobs:
        if not job.storage_path:
            continue
        try:
            await object_storage.delete(job.storage_path)
        except Exception:
            logger.exception(
                "export_archive_expiry_delete_failed",
                export_job_id=str(job.id),
            )
            continue
        async with db_deps.AsyncSessionLocal() as session:
            result = await session.exec(select(ExportJob).where(ExportJob.id == job.id))
            current_job = result.one_or_none()
            if current_job is None:
                continue
            current_job.storage_path = None
            if current_job.status == EXPORT_STATUS_READY:
                current_job.status = EXPORT_STATUS_EXPIRED
            session.add(current_job)
            await session.commit()


async def _export_generation_loop() -> None:
    while True:
        try:
            await process_next_export_job()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("export_generation_worker_iteration_failed")
        await asyncio.sleep(5)


async def _export_cleanup_loop() -> None:
    while True:
        try:
            await cleanup_expired_export_archives()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("export_cleanup_worker_iteration_failed")
        await asyncio.sleep(5)


async def export_worker() -> None:
    workers = [
        asyncio.create_task(_export_generation_loop()),
        asyncio.create_task(_export_cleanup_loop()),
    ]
    try:
        await asyncio.gather(*workers)
    finally:
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
