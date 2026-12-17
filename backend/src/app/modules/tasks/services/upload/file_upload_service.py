import math
from datetime import datetime, timezone
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from botocore.exceptions import ClientError
from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.datetime_utils import as_utc
from src.app.core.exceptions import BadRequestException
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.modules.tasks.models.FileUpload import FileUploadCreate, FileUploadSession
from backend.src.app.modules.tasks.services.task.task_definition import _accepted_upload_type
from backend.src.app.modules.tasks.services.upload.upload_completion import (
    _find_completed_file,
    _serialize_uploaded_parts,
    complete_file_upload as complete_file_upload,
)
from backend.src.app.modules.tasks.services.upload.upload_status import (
    UPLOAD_ABORTED,
    UPLOAD_COMPLETED,
    UPLOAD_PENDING,
)
from backend.src.app.modules.tasks.services.upload.upload_validation import (
    _get_task_for_upload,
    _validate_new_target,
)

logger = get_logger(__name__)


def _clean_filename(filename: str) -> str:
    cleaned = PurePosixPath(filename.replace("\\", "/")).name.strip()
    if not cleaned or cleaned in {".", ".."}:
        raise BadRequestException("Uploaded files must have a valid filename")
    return cleaned[:255]


async def initiate_file_upload(
    session: AsyncSession,
    user_id: UUID,
    request: FileUploadCreate,
) -> FileUploadSession:
    original_name = _clean_filename(request.original_name)
    content_type = request.content_type.lower().split(";", maxsplit=1)[0].strip()
    if not _accepted_upload_type(content_type):
        raise BadRequestException("Only image, audio, video, and PDF files are allowed")
    if request.size_bytes > settings.MAX_UPLOAD_FILE_SIZE_BYTES:
        raise BadRequestException(
            f"Files must be no larger than {settings.MAX_UPLOAD_FILE_SIZE_BYTES} bytes"
        )
    part_size = settings.S3_MULTIPART_PART_SIZE_BYTES
    if math.ceil(request.size_bytes / part_size) > 10_000:
        raise BadRequestException("The file would require too many upload parts")

    existing_result = await session.exec(
        select(FileUploadSession).where(
            FileUploadSession.client_upload_id == request.client_upload_id
        )
    )
    existing = existing_result.one_or_none()
    question_key = (
        (request.question_key or "answer")
        if request.purpose == "assignment_response"
        else None
    )
    if request.purpose == "task_resource" and request.question_key is not None:
        raise BadRequestException("Task resource uploads cannot have a question key")
    if existing is not None:
        if (
            existing.user_id != user_id
            or existing.purpose != request.purpose
            or existing.task_id != request.task_id
            or existing.assignment_id != request.assignment_id
            or existing.question_key != question_key
            or existing.original_name != original_name
            or existing.content_type != content_type
            or existing.size_bytes != request.size_bytes
        ):
            raise HTTPException(status_code=409, detail="Upload identifier conflict")
        if existing.status == UPLOAD_ABORTED or as_utc(
            existing.expires_at
        ) <= datetime.now(timezone.utc):
            raise HTTPException(status_code=410, detail="Upload session expired")
        return existing

    task, expires_at = await _validate_new_target(
        session,
        user_id,
        request,
        content_type,
        request.size_bytes,
    )
    del task
    prefix = (
        f"tasks/{request.task_id}"
        if request.purpose == "task_resource"
        else f"assignment-responses/{request.assignment_id}"
    )
    suffix = PurePosixPath(original_name).suffix.lower()
    storage_path = f"{prefix}/{uuid4().hex}{suffix}"
    multipart_upload_id = await object_storage.create_multipart_upload(
        storage_path,
        content_type,
    )
    upload = FileUploadSession(
        user_id=user_id,
        client_upload_id=request.client_upload_id,
        purpose=request.purpose,
        task_id=request.task_id,
        assignment_id=request.assignment_id,
        question_key=question_key,
        storage_path=storage_path,
        multipart_upload_id=multipart_upload_id,
        original_name=original_name,
        content_type=content_type,
        size_bytes=request.size_bytes,
        part_size_bytes=part_size,
        status=UPLOAD_PENDING,
        expires_at=expires_at,
    )
    committed = False
    try:
        session.add(upload)
        await session.commit()
        committed = True
        await session.refresh(upload)
    except SQLAlchemyError:
        await session.rollback()
        raise
    finally:
        if not committed:
            await object_storage.abort_multipart_upload(
                storage_path, multipart_upload_id
            )
    logger.info(
        "multipart_upload_started",
        upload_session_id=str(upload.id),
        owner_id=str(user_id),
        purpose=upload.purpose,
        size_bytes=upload.size_bytes,
    )
    return upload


async def get_owned_upload_session(
    session: AsyncSession,
    upload_id: UUID,
    user_id: UUID,
    task_resources_only: bool = False,
) -> FileUploadSession:
    query = (
        select(FileUploadSession)
        .where(
            FileUploadSession.id == upload_id,
            FileUploadSession.user_id == user_id,
        )
        .with_for_update()
    )
    if task_resources_only:
        query = query.where(FileUploadSession.purpose == "task_resource")
    result = await session.exec(query)
    upload = result.one_or_none()
    if upload is None:
        raise HTTPException(status_code=404, detail="Upload session not found")
    if upload.status == UPLOAD_PENDING:
        if as_utc(upload.expires_at) <= datetime.now(timezone.utc):
            try:
                await object_storage.abort_multipart_upload(
                    upload.storage_path,
                    upload.multipart_upload_id,
                )
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") != "NoSuchUpload":
                    raise
            upload.status = UPLOAD_ABORTED
            session.add(upload)
            await session.commit()
            raise HTTPException(status_code=410, detail="Upload session expired")
        await _get_task_for_upload(session, upload)
    return upload


async def read_upload_session(
    session: AsyncSession,
    upload: FileUploadSession,
) -> tuple[list[int], UUID | None]:
    uploaded_parts: list[int] = []
    file_id: UUID | None = None
    if upload.status == UPLOAD_PENDING:
        parts = await object_storage.list_uploaded_parts(
            upload.storage_path,
            upload.multipart_upload_id,
        )
        uploaded_parts = _serialize_uploaded_parts(parts)
    elif upload.status == UPLOAD_COMPLETED:
        file_result = await _find_completed_file(session, upload)
        file_id = file_result.file_id
    return uploaded_parts, file_id


async def create_part_urls(
    upload: FileUploadSession,
    part_numbers: list[int],
) -> list[dict[str, object]]:
    expires_at = as_utc(upload.expires_at)
    remaining_seconds = int((expires_at - datetime.now(timezone.utc)).total_seconds())
    if remaining_seconds <= 0:
        raise HTTPException(status_code=410, detail="Upload session expired")
    url_ttl = min(settings.S3_PRESIGNED_URL_TTL_SECONDS, remaining_seconds)
    total_parts = math.ceil(upload.size_bytes / upload.part_size_bytes)
    if len(set(part_numbers)) != len(part_numbers) or any(
        part_number < 1 or part_number > total_parts for part_number in part_numbers
    ):
        raise BadRequestException("Invalid multipart part numbers")
    urls: list[dict[str, object]] = []
    for part_number in part_numbers:
        url = await object_storage.presign_upload_part(
            upload.storage_path,
            upload.multipart_upload_id,
            part_number,
            expires_in_seconds=url_ttl,
        )
        urls.append({"part_number": part_number, "url": url})
    return urls


async def abort_file_upload(
    session: AsyncSession,
    upload: FileUploadSession,
) -> None:
    if upload.status == UPLOAD_COMPLETED:
        raise HTTPException(
            status_code=409, detail="Completed uploads cannot be aborted"
        )
    if upload.status == UPLOAD_PENDING:
        try:
            await object_storage.abort_multipart_upload(
                upload.storage_path,
                upload.multipart_upload_id,
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "NoSuchUpload":
                raise
        upload.status = UPLOAD_ABORTED
        session.add(upload)
        await session.commit()
        logger.info(
            "multipart_upload_aborted",
            upload_session_id=str(upload.id),
            owner_id=str(upload.user_id),
        )
