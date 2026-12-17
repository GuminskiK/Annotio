from uuid import UUID

from sqlalchemy import or_
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.storage import object_storage
from src.app.modules.tasks.models.FileUpload import FileUploadSession


async def delete_upload_sessions(
    session: AsyncSession, task_ids: list[UUID], assignment_ids: list[UUID]
) -> None:
    filters = []
    if task_ids:
        filters.append(col(FileUploadSession.task_id).in_(task_ids))
    if assignment_ids:
        filters.append(col(FileUploadSession.assignment_id).in_(assignment_ids))
    if not filters:
        return
    result = await session.exec(select(FileUploadSession).where(or_(*filters)))
    for upload in result.all():
        if upload.status == "pending":
            await object_storage.abort_multipart_upload(
                upload.storage_path, upload.multipart_upload_id
            )
        await session.delete(upload)
