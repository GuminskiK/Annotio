import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID

from sqlmodel import col, select

from src.app.core.config import settings
from src.app.core.datetime_utils import as_utc
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_deps
from src.app.modules.tasks.models.ExportJob import ExportJob
from backend.src.app.modules.tasks.services.export.export import (
    build_export_manifest,
)

from backend.src.app.modules.tasks.services.export.export_job_status import (
    EXPORT_STATUS_QUEUED as EXPORT_STATUS_QUEUED,
    EXPORT_STATUS_PROCESSING as EXPORT_STATUS_PROCESSING,
    EXPORT_STATUS_READY as EXPORT_STATUS_READY,
    EXPORT_STATUS_DOWNLOADED as EXPORT_STATUS_DOWNLOADED,
    EXPORT_STATUS_FAILED as EXPORT_STATUS_FAILED,
    EXPORT_STATUS_EXPIRED as EXPORT_STATUS_EXPIRED,
)
from backend.src.app.modules.tasks.services.export.export_job_requests import (
    create_task_export_job as create_task_export_job,
    create_campaign_export_job as create_campaign_export_job,
    list_user_export_jobs as list_user_export_jobs,
    get_user_export_job as get_user_export_job,
    retry_user_export_job as retry_user_export_job,
    mark_assignments_downloaded as mark_assignments_downloaded,
    confirm_export_download as confirm_export_download,
)


logger = get_logger(__name__)


def _archive_ttl(size_bytes: int) -> timedelta:
    if size_bytes <= 1024**3:
        return timedelta(hours=1)
    if size_bytes <= 10 * 1024**3:
        return timedelta(hours=6)
    return timedelta(hours=24)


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
            expires_at=datetime.now(timezone.utc) + _archive_ttl(size_bytes),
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
            or (job.expires_at is not None and as_utc(job.expires_at) <= now)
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
        await asyncio.sleep(settings.EXPORT_WORKER_INTERVAL_SECONDS)


async def _export_cleanup_loop() -> None:
    while True:
        try:
            await cleanup_expired_export_archives()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("export_cleanup_worker_iteration_failed")
        await asyncio.sleep(settings.EXPORT_WORKER_INTERVAL_SECONDS)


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
