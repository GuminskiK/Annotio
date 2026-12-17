import asyncio
from datetime import datetime, timezone

from sqlmodel import select
from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_deps
from src.app.modules.tasks.models.FileUpload import FileUploadSession

logger = get_logger(__name__)


async def cleanup_expired_uploads_once() -> int:
    async with db_deps.AsyncSessionLocal() as session:
        result = await session.exec(
            select(FileUploadSession)
            .where(
                FileUploadSession.status == "pending",
                FileUploadSession.expires_at <= datetime.now(timezone.utc),
            )
            .order_by(FileUploadSession.expires_at)
            .limit(settings.UPLOAD_CLEANUP_BATCH_SIZE)
            .with_for_update(skip_locked=True)
        )
        uploads = list(result.all())
        cleaned_count = 0
        for upload in uploads:
            await object_storage.abort_multipart_upload(
                upload.storage_path,
                upload.multipart_upload_id,
            )
            upload.status = "aborted"
            session.add(upload)
            cleaned_count += 1
        if uploads:
            await session.commit()

    if cleaned_count:
        logger.info("expired_multipart_uploads_cleaned", count=cleaned_count)
    return cleaned_count


async def file_upload_worker() -> None:
    while True:
        try:
            await asyncio.sleep(settings.UPLOAD_CLEANUP_INTERVAL_SECONDS)
            await cleanup_expired_uploads_once()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.exception(
                "file_upload_worker_run_failed",
                error_type=type(error).__name__,
            )
