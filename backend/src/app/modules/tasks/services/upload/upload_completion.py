import math
from datetime import datetime, timezone
from uuid import UUID

from botocore.exceptions import ClientError
from fastapi import HTTPException
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import BadRequestException
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.FileUpload import FileUploadResult, FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.Tasks import Task
from src.app.modules.tasks.services.upload.upload_status import (
    UPLOAD_COMPLETED,
    UPLOAD_PENDING,
)
from src.app.modules.tasks.services.upload.upload_validation import (
    _get_task_for_upload,
    _validate_resource_question,
)

logger = get_logger(__name__)


def _make_result(
    upload: FileUploadSession,
    file_id: UUID,
    url: str | None = None,
) -> FileUploadResult:
    return FileUploadResult(
        file_id=file_id,
        original_name=upload.original_name,
        content_type=upload.content_type,
        size_bytes=upload.size_bytes,
        url=url,
    )


async def _find_completed_file(
    session: AsyncSession,
    upload: FileUploadSession,
) -> FileUploadResult:
    if upload.purpose == "task_resource":
        result = await session.exec(
            select(ResourceFile).where(
                ResourceFile.storage_path == upload.storage_path,
                ResourceFile.task_id == upload.task_id,
            )
        )
        stored_file = result.one_or_none()
        if stored_file is None:
            raise RuntimeError("Completed task upload has no resource metadata")
        return _make_result(upload, stored_file.id)

    result = await session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.storage_path == upload.storage_path
        )
    )
    stored_file = result.one_or_none()
    if stored_file is None:
        raise RuntimeError("Completed response upload has no file metadata")
    return _make_result(
        upload,
        stored_file.id,
        url=(
            f"/api/task_assignments/{upload.assignment_id}/"
            f"response-files/{stored_file.id}"
        ),
    )


def _serialize_uploaded_parts(parts: list[dict[str, int | str]]) -> list[int]:
    return sorted(int(part["part_number"]) for part in parts)


async def complete_file_upload(
    session: AsyncSession,
    upload: FileUploadSession,
) -> FileUploadResult:
    if upload.status == UPLOAD_COMPLETED:
        return await _find_completed_file(session, upload)
    if upload.status != UPLOAD_PENDING:
        raise HTTPException(status_code=409, detail="Upload session is not active")
    if upload.purpose == "task_resource":
        if upload.task_id is None:
            raise HTTPException(status_code=404, detail="Upload target not found")
        campaign_result = await session.exec(
            select(Campaign)
            .join(Task, Task.campaign_id == Campaign.id)
            .where(
                Task.id == upload.task_id,
                Task.owner_id == upload.user_id,
            )
            .with_for_update()
        )
        campaign = campaign_result.one_or_none()
        task_result = await session.exec(
            select(Task).where(
                Task.id == upload.task_id,
                Task.owner_id == upload.user_id,
                Task.active.is_(True),
            )
        )
        task = task_result.one_or_none()
        if (
            campaign is None
            or campaign.status not in {CampaignStatus.DRAFT, CampaignStatus.PAUSED}
            or task is None
        ):
            raise HTTPException(
                status_code=409,
                detail="Task files cannot be changed in this campaign state",
            )
        _validate_resource_question(task, upload.question_key)

    expected_part_count = math.ceil(upload.size_bytes / upload.part_size_bytes)
    try:
        parts = await object_storage.list_uploaded_parts(
            upload.storage_path,
            upload.multipart_upload_id,
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") not in {
            "NoSuchUpload",
            "NoSuchKey",
            "404",
        }:
            raise
        parts = []

    if parts:
        if _serialize_uploaded_parts(parts) != list(range(1, expected_part_count + 1)):
            raise BadRequestException("Upload is missing one or more parts")
        for index, part in enumerate(parts, start=1):
            expected_size = (
                upload.part_size_bytes
                if index < expected_part_count
                else upload.size_bytes
                - upload.part_size_bytes * (expected_part_count - 1)
            )
            if int(part["size_bytes"]) != expected_size:
                raise BadRequestException("An uploaded part has an invalid size")
        await object_storage.complete_multipart_upload(
            upload.storage_path,
            upload.multipart_upload_id,
            parts,
        )
    else:
        try:
            stored_object = await object_storage.head_object(upload.storage_path)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") not in {
                "NoSuchKey",
                "404",
                "NotFound",
            }:
                raise
            raise BadRequestException("Upload is missing one or more parts") from error
        if int(stored_object.get("ContentLength", -1)) != upload.size_bytes:
            raise BadRequestException("The completed upload has an invalid size")

    stored_object = await object_storage.head_object(upload.storage_path)
    if int(stored_object.get("ContentLength", -1)) != upload.size_bytes:
        raise BadRequestException("The completed upload has an invalid size")

    now = datetime.now(timezone.utc)
    if upload.purpose == "task_resource":
        resource = ResourceFile(
            task_id=upload.task_id,
            question_key=upload.question_key,
            storage_path=upload.storage_path,
            original_name=upload.original_name,
            content_type=upload.content_type,
            size_bytes=upload.size_bytes,
        )
        session.add(resource)
        upload.status = UPLOAD_COMPLETED
        upload.completed_at = now
        session.add(upload)
        await session.commit()
        await session.refresh(resource)
        file_id = resource.id
        url = None
    else:
        await _get_task_for_upload(session, upload)
        response_file = AssignmentResponseFile(
            assignment_id=upload.assignment_id,
            question_key=upload.question_key or "answer",
            storage_path=upload.storage_path,
            original_name=upload.original_name,
            content_type=upload.content_type,
            size_bytes=upload.size_bytes,
        )
        session.add(response_file)
        upload.status = UPLOAD_COMPLETED
        upload.completed_at = now
        session.add(upload)
        await session.commit()
        await session.refresh(response_file)
        file_id = response_file.id
        url = (
            f"/api/task_assignments/{upload.assignment_id}/"
            f"response-files/{response_file.id}"
        )

    logger.info(
        "multipart_upload_completed",
        upload_session_id=str(upload.id),
        owner_id=str(upload.user_id),
        purpose=upload.purpose,
        size_bytes=upload.size_bytes,
    )
    return _make_result(upload, file_id, url)
