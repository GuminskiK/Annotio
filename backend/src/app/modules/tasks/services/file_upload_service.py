import math
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from botocore.exceptions import ClientError
from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.exceptions import BadRequestException
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.FileUpload import (
    FileUploadCreate,
    FileUploadResult,
    FileUploadSession,
)
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType, TaskContentType
from src.app.modules.tasks.services.task_crud import (
    _accepted_upload_type,
    _task_resource_type_matches,
)

logger = get_logger(__name__)

UPLOAD_PENDING = "pending"
UPLOAD_COMPLETED = "completed"
UPLOAD_ABORTED = "aborted"


def _clean_filename(filename: str) -> str:
    cleaned = PurePosixPath(filename.replace("\\", "/")).name.strip()
    if not cleaned or cleaned in {".", ".."}:
        raise BadRequestException("Uploaded files must have a valid filename")
    return cleaned[:255]


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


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
            select(ResourceFile).where(ResourceFile.storage_path == upload.storage_path)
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


async def _get_task_for_upload(
    session: AsyncSession,
    upload: FileUploadSession,
) -> Task:
    if upload.purpose == "task_resource":
        if upload.task_id is None:
            raise RuntimeError("Task upload session has no task")
        result = await session.exec(
            select(Task).where(
                Task.id == upload.task_id,
                Task.owner_id == upload.user_id,
            )
        )
        task = result.one_or_none()
        if task is None:
            raise HTTPException(status_code=404, detail="Upload target not found")
        if task.task_content_type == TaskContentType.TEXT:
            raise BadRequestException("Text tasks do not accept resource files")
        if not _task_resource_type_matches(
            task.task_content_type,
            upload.content_type,
        ):
            expected_type = (
                "image or video"
                if task.task_content_type == TaskContentType.QUESTIONNAIRE
                else task.task_content_type.value
            )
            raise BadRequestException(
                f"Expected {expected_type} files for this task"
            )
        return task

    if upload.assignment_id is None:
        raise RuntimeError("Assignment upload session has no assignment")
    assignment_result = await session.exec(
        select(TaskAssignment)
        .where(
            TaskAssignment.id == upload.assignment_id,
            TaskAssignment.worker_id == upload.user_id,
        )
        .with_for_update()
    )
    assignment = assignment_result.one_or_none()
    expires_at = assignment.expires_at if assignment is not None else None
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if (
        assignment is None
        or assignment.status != TaskAssignmentStatus.RESERVED
        or expires_at is None
        or expires_at <= datetime.now(timezone.utc)
    ):
        raise HTTPException(status_code=404, detail="Upload target not found")
    if assignment.task_id is None:
        raise HTTPException(status_code=404, detail="Upload target not found")
    task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
    task = task_result.one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Upload target not found")

    if upload.question_key == "answer":
        if task.task_answer_type != TaskAnswerType.FILE:
            raise BadRequestException("This task does not accept file answers")
    else:
        questions = task.data_json.get("questions", [])
        if (
            task.task_answer_type != TaskAnswerType.QUESTIONNAIRE
            or not any(
                isinstance(question, dict)
                and question.get("id") == upload.question_key
                and question.get("answer_type") == "file"
                for question in questions
            )
        ):
            raise BadRequestException("This question does not accept file answers")
    return task


async def _validate_new_target(
    session: AsyncSession,
    user_id: UUID,
    request: FileUploadCreate,
    content_type: str,
    size_bytes: int,
) -> tuple[Task, datetime]:
    if request.purpose == "task_resource":
        if request.task_id is None or request.assignment_id is not None:
            raise BadRequestException("A task resource upload needs a task identifier")
        campaign_result = await session.exec(
            select(Campaign)
            .join(Task, Task.campaign_id == Campaign.id)
            .where(
                Task.id == request.task_id,
                Task.owner_id == user_id,
            )
            .with_for_update()
        )
        campaign = campaign_result.one_or_none()
        if (
            campaign is None
            or campaign.status
            not in {CampaignStatus.DRAFT, CampaignStatus.PAUSED}
        ):
            raise HTTPException(status_code=409, detail="Task files cannot be changed in this campaign state")
        result = await session.exec(
            select(Task)
            .where(
                Task.id == request.task_id,
                Task.owner_id == user_id,
                Task.active.is_(True),
            )
            .with_for_update()
        )
        task = result.one_or_none()
        if task is None:
            raise HTTPException(status_code=404, detail="Upload target not found")
        if task.task_content_type == TaskContentType.TEXT:
            raise BadRequestException("Text tasks do not accept resource files")
        if not _task_resource_type_matches(task.task_content_type, content_type):
            expected_type = (
                "image or video"
                if task.task_content_type == TaskContentType.QUESTIONNAIRE
                else task.task_content_type.value
            )
            raise BadRequestException(
                f"Expected {expected_type} files for this task"
            )
        resources_result = await session.exec(
            select(ResourceFile).where(ResourceFile.task_id == task.id)
        )
        resources = list(resources_result.all())
        pending_result = await session.exec(
            select(FileUploadSession).where(
                FileUploadSession.task_id == task.id,
                FileUploadSession.status == UPLOAD_PENDING,
                FileUploadSession.expires_at > datetime.now(timezone.utc),
            )
        )
        pending = list(pending_result.all())
        max_files = (
            1
            if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE
            else settings.MAX_TASK_UPLOAD_FILES
        )
        if len(resources) + len(pending) >= max_files:
            raise BadRequestException(
                f"A task may have at most {max_files} input files"
            )
        used_bytes = 0
        for resource in resources:
            resource_size = resource.size_bytes
            if resource_size is None:
                stored_object = await object_storage.head_object(resource.storage_path)
                resource_size = int(stored_object["ContentLength"])
                resource.size_bytes = resource_size
                session.add(resource)
            used_bytes += resource_size
        used_bytes += sum(upload.size_bytes for upload in pending)
        if used_bytes + size_bytes > settings.MAX_TASK_RESOURCE_SIZE_BYTES:
            raise BadRequestException("The total task resource size limit has been reached")
        return task, datetime.now(timezone.utc) + timedelta(
            hours=settings.UPLOAD_SESSION_TTL_HOURS
        )

    if request.assignment_id is None or request.task_id is not None:
        raise BadRequestException(
            "An assignment response upload needs an assignment identifier"
        )
    question_key = request.question_key or "answer"
    assignment_result = await session.exec(
        select(TaskAssignment)
        .where(
            TaskAssignment.id == request.assignment_id,
            TaskAssignment.worker_id == user_id,
        )
        .with_for_update()
    )
    assignment = assignment_result.one_or_none()
    expires_at = assignment.expires_at if assignment is not None else None
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if (
        assignment is None
        or assignment.status != TaskAssignmentStatus.RESERVED
        or expires_at is None
        or expires_at <= now
        or assignment.task_id is None
    ):
        raise HTTPException(status_code=404, detail="Upload target not found")
    task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
    task = task_result.one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Upload target not found")
    if question_key == "answer":
        if task.task_answer_type != TaskAnswerType.FILE:
            raise BadRequestException("This task does not accept file answers")
    else:
        questions = task.data_json.get("questions", [])
        if (
            task.task_answer_type != TaskAnswerType.QUESTIONNAIRE
            or not any(
                isinstance(question, dict)
                and question.get("id") == question_key
                and question.get("answer_type") == "file"
                for question in questions
            )
        ):
            raise BadRequestException("This question does not accept file answers")

    existing_result = await session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.assignment_id == assignment.id
        )
    )
    existing = list(existing_result.all())
    pending_result = await session.exec(
        select(FileUploadSession).where(
            FileUploadSession.assignment_id == assignment.id,
            FileUploadSession.status == UPLOAD_PENDING,
            FileUploadSession.expires_at > now,
        )
    )
    pending = list(pending_result.all())
    question_file_count = sum(file.question_key == question_key for file in existing)
    question_file_count += sum(upload.question_key == question_key for upload in pending)
    if question_file_count >= 10:
        raise BadRequestException("A maximum of 10 files is allowed for each answer")
    used_bytes = sum(file.size_bytes for file in existing) + sum(
        upload.size_bytes for upload in pending
    )
    if used_bytes + size_bytes > settings.MAX_ASSIGNMENT_RESPONSE_SIZE_BYTES:
        raise BadRequestException("The assignment response file limit has been reached")
    return task, min(
        expires_at,
        now + timedelta(hours=settings.UPLOAD_SESSION_TTL_HOURS),
    )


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
        if (
            existing.status == UPLOAD_ABORTED
            or _as_utc(existing.expires_at) <= datetime.now(timezone.utc)
        ):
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
            await object_storage.abort_multipart_upload(storage_path, multipart_upload_id)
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
        if _as_utc(upload.expires_at) <= datetime.now(timezone.utc):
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


def _serialize_uploaded_parts(parts: list[dict[str, int | str]]) -> list[int]:
    return sorted(int(part["part_number"]) for part in parts)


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
    total_parts = math.ceil(upload.size_bytes / upload.part_size_bytes)
    if (
        len(set(part_numbers)) != len(part_numbers)
        or any(part_number < 1 or part_number > total_parts for part_number in part_numbers)
    ):
        raise BadRequestException("Invalid multipart part numbers")
    urls: list[dict[str, object]] = []
    for part_number in part_numbers:
        url = await object_storage.presign_upload_part(
            upload.storage_path,
            upload.multipart_upload_id,
            part_number,
        )
        urls.append({"part_number": part_number, "url": url})
    return urls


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
            or campaign.status
            not in {CampaignStatus.DRAFT, CampaignStatus.PAUSED}
            or task is None
        ):
            raise HTTPException(
                status_code=409,
                detail="Task files cannot be changed in this campaign state",
            )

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
                else upload.size_bytes - upload.part_size_bytes * (expected_part_count - 1)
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


async def abort_file_upload(
    session: AsyncSession,
    upload: FileUploadSession,
) -> None:
    if upload.status == UPLOAD_COMPLETED:
        raise HTTPException(status_code=409, detail="Completed uploads cannot be aborted")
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
