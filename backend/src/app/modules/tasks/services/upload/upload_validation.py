from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.datetime_utils import as_utc
from src.app.core.exceptions import BadRequestException
from src.app.core.storage import object_storage
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.FileUpload import FileUploadCreate, FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType, TaskContentType
from src.app.modules.tasks.services.task.task_definition import _task_resource_type_matches
from src.app.modules.tasks.services.upload.upload_status import UPLOAD_PENDING


def _validate_resource_question(task: Task, question_key: str | None) -> None:
    if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
        questions = task.data_json.get("questions", [])
        if not question_key or not any(
            isinstance(question, dict) and question.get("id") == question_key
            for question in questions
        ):
            raise BadRequestException("A valid questionnaire question is required")
    elif question_key is not None:
        raise BadRequestException("Only questionnaire resources may have a question key")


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
        _validate_resource_question(task, upload.question_key)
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
            raise BadRequestException(f"Expected {expected_type} files for this task")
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
        expires_at = as_utc(expires_at)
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
        raise BadRequestException("Questionnaire answers cannot contain uploaded files")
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
        if campaign is None or campaign.status not in {
            CampaignStatus.DRAFT,
            CampaignStatus.PAUSED,
        }:
            raise HTTPException(
                status_code=409,
                detail="Task files cannot be changed in this campaign state",
            )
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
        _validate_resource_question(task, request.question_key)
        if task.task_content_type == TaskContentType.TEXT:
            raise BadRequestException("Text tasks do not accept resource files")
        if not _task_resource_type_matches(task.task_content_type, content_type):
            expected_type = (
                "image or video"
                if task.task_content_type == TaskContentType.QUESTIONNAIRE
                else task.task_content_type.value
            )
            raise BadRequestException(f"Expected {expected_type} files for this task")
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
        max_files = settings.MAX_TASK_UPLOAD_FILES
        if len(resources) + len(pending) >= max_files:
            raise BadRequestException(
                f"A task may have at most {max_files} input files"
            )
        if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE and any(
            item.question_key == request.question_key for item in [*resources, *pending]
        ):
            raise BadRequestException("Each question may have at most one reference file")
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
            raise BadRequestException(
                "The total task resource size limit has been reached"
            )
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
        expires_at = as_utc(expires_at)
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
        raise BadRequestException("Questionnaire answers cannot contain uploaded files")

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
    question_file_count += sum(
        upload.question_key == question_key for upload in pending
    )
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
