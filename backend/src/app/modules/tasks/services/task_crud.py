from uuid import UUID
from decimal import Decimal
from typing import Any, cast
from fastapi import UploadFile

from sqlalchemy import asc, desc, or_
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.core.exceptions import (
    RewardTooLowException,
    TaskAlreadyHaveAssignmentException,
    TaskNotFoundException,
    CampaignIDRequiredException,
    CampaignNotFoundException,
    CampaignNotDraft,
    TimeLimitTooShortException
)
from src.app.modules.tasks.models.TaskAssignments import (
    TASK_SLOT_OCCUPYING_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
    TaskContentType,
    TaskAnswerType,
    TaskCreate,
    TaskListItem,
    TaskPage,
    TaskUpdate,
)
from src.app.core.storage import object_storage
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.core.exceptions import BadRequestException

logger = get_logger(__name__)


def _validate_task_definition(task: TaskCreate) -> None:
    if task.task_answer_type in {
        TaskAnswerType.SINGLE_CHOICE,
        TaskAnswerType.MULTIPLE_CHOICE,
    }:
        options = task.data_json.get("options")
        if (
            not isinstance(options, list)
            or not options
            or any(not isinstance(option, str) or not option.strip() for option in options)
        ):
            raise BadRequestException("Choice tasks need answer options")
        return
    if task.task_answer_type != TaskAnswerType.QUESTIONNAIRE:
        return

    questions = task.data_json.get("questions")
    if not isinstance(questions, list) or not questions:
        raise BadRequestException("A questionnaire must contain at least one question")
    if len(questions) > 100:
        raise BadRequestException("A questionnaire may contain at most 100 questions")

    supported_types = {"text", "single_choice", "multiple_choice", "file"}
    question_ids: set[str] = set()
    for question in questions:
        if not isinstance(question, dict):
            raise BadRequestException("Invalid questionnaire question")
        if (
            not isinstance(question.get("id"), str)
            or not question["id"]
            or question["id"] == "answer"
            or len(question["id"]) > 100
        ):
            raise BadRequestException("Every question needs an identifier")
        if question["id"] in question_ids:
            raise BadRequestException("Question identifiers must be unique")
        question_ids.add(question["id"])
        if not isinstance(question.get("prompt"), str) or not question["prompt"].strip():
            raise BadRequestException("Every question needs a prompt")
        answer_type = question.get("answer_type")
        if not isinstance(answer_type, str) or answer_type not in supported_types:
            raise BadRequestException("Unsupported questionnaire answer type")
        if answer_type in {"single_choice", "multiple_choice"}:
            options = question.get("options")
            if (
                not isinstance(options, list)
                or not options
                or any(not isinstance(option, str) or not option.strip() for option in options)
            ):
                raise BadRequestException("Choice questions need answer options")


def _accepted_upload_type(content_type: str) -> bool:
    normalized_type = content_type.lower().split(";", maxsplit=1)[0].strip()
    return (
        normalized_type == "application/pdf"
        or normalized_type.startswith(("audio/", "video/"))
        or (
            normalized_type.startswith("image/")
            and normalized_type != "image/svg+xml"
        )
    )


def _content_type_prefix(content_type: str) -> str:
    return content_type.lower().split("/", maxsplit=1)[0]


async def _read_task_upload(file: UploadFile) -> tuple[bytes, str, str]:
    if not file.filename:
        raise BadRequestException("Uploaded files must have a filename")
    content_type = file.content_type or "application/octet-stream"
    if not _accepted_upload_type(content_type):
        raise BadRequestException("Only image, audio, video, and PDF files are allowed")
    data = await file.read(settings.MAX_UPLOAD_FILE_SIZE_BYTES + 1)
    if len(data) > settings.MAX_UPLOAD_FILE_SIZE_BYTES:
        raise BadRequestException(
            f"Files must be no larger than {settings.MAX_UPLOAD_FILE_SIZE_BYTES} bytes"
        )
    return data, content_type, file.filename


async def create_task(session: AsyncSession, task: TaskCreate, owner_id: UUID):

    _validate_task_definition(task)
    if task.campaign_id is None:
        raise CampaignIDRequiredException()

    campaign_result = await session.exec(select(Campaign).where(Campaign.id == task.campaign_id, Campaign.client_id == owner_id))
    campaign = campaign_result.one_or_none()

    if campaign is None:
        raise CampaignNotFoundException()

    if campaign.client_id != owner_id:
        raise CampaignNotFoundException()

    if campaign.status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    if task.reward is not None and task.reward < settings.MIN_REWARD_AMOUNT:
        raise RewardTooLowException()
    if task.time_limit_minutes is not None and task.time_limit_minutes < settings.MIN_TASK_TIME_LIMIT_MINUTES:
        raise TimeLimitTooShortException()
    
    data = task.model_dump(exclude={"owner_id"})
    db_task = Task(**data)
    db_task.owner_id = owner_id
    session.add(db_task)
    await session.commit()
    await session.refresh(db_task)
    logger.info(
        "task_created",
        task_id=str(db_task.id),
        campaign_id=str(db_task.campaign_id),
        owner_id=str(owner_id),
        reward=str(db_task.reward),
        required_assignments=db_task.required_assignments,
    )

    return db_task


async def upload_task_files(
    session: AsyncSession,
    task_id: UUID,
    owner_id: UUID,
    files: list[UploadFile],
) -> list[ResourceFile]:
    result = await session.exec(
        select(Task).where(Task.id == task_id, Task.owner_id == owner_id)
    )
    task = result.one_or_none()
    if task is None:
        raise TaskNotFoundException()

    if task.task_content_type == TaskContentType.TEXT:
        logger.warning("task_resource_upload_rejected_text_task", task_id=str(task_id), owner_id=str(owner_id))
        raise BadRequestException("Text tasks do not accept resource files")
    if len(files) > settings.MAX_TASK_UPLOAD_FILES:
        raise BadRequestException(
            f"A task may have at most {settings.MAX_TASK_UPLOAD_FILES} input files"
        )

    resources: list[ResourceFile] = []
    uploaded_paths: list[str] = []
    total_size = 0
    committed = False
    try:
        for file in files:
            data, content_type, filename = await _read_task_upload(file)
            total_size += len(data)
            if total_size > settings.MAX_UPLOAD_REQUEST_SIZE_BYTES:
                raise BadRequestException("The total upload size exceeds the request limit")
            expected_prefix = task.task_content_type.value
            if _content_type_prefix(content_type) != expected_prefix:
                raise BadRequestException(f"Expected {expected_prefix} files for this task")
            object_name = await object_storage.upload(data, filename, content_type)
            uploaded_paths.append(object_name)
            resources.append(
                ResourceFile(
                    task_id=task_id,
                    storage_path=object_name,
                    original_name=filename,
                )
            )

        session.add_all(resources)
        await session.commit()
        committed = True
    finally:
        if not committed:
            await session.rollback()
            for object_name in uploaded_paths:
                await object_storage.delete(object_name)

    for resource in resources:
        await session.refresh(resource)
    logger.info(
        "task_resources_uploaded",
        task_id=str(task_id),
        owner_id=str(owner_id),
        resource_count=len(resources),
    )
    return resources


async def create_bulk_tasks(
    session: AsyncSession,
    task: TaskCreate,
    owner_id: UUID,
    files: list[UploadFile],
) -> list[Task]:
    _validate_task_definition(task)
    if task.task_content_type == TaskContentType.TEXT:
        raise BadRequestException("Bulk tasks require image, audio, or video content")
    if not files:
        raise BadRequestException("Upload at least one file to create bulk tasks")
    if len(files) > settings.MAX_TASK_UPLOAD_FILES:
        raise BadRequestException(
            f"A bulk request may create at most {settings.MAX_TASK_UPLOAD_FILES} tasks"
        )

    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == task.campaign_id,
            Campaign.client_id == owner_id,
        )
    )
    campaign = campaign_result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()
    if task.reward < settings.MIN_REWARD_AMOUNT:
        raise RewardTooLowException()
    if task.time_limit_minutes < settings.MIN_TASK_TIME_LIMIT_MINUTES:
        raise TimeLimitTooShortException()

    tasks = [
        Task(**task.model_dump(exclude={"owner_id"}), owner_id=owner_id)
        for _ in files
    ]
    session.add_all(tasks)
    await session.flush()

    uploaded_paths: list[str] = []
    total_size = 0
    committed = False
    try:
        resources: list[ResourceFile] = []
        expected_prefix = task.task_content_type.value
        for file, db_task in zip(files, tasks):
            data, content_type, filename = await _read_task_upload(file)
            total_size += len(data)
            if total_size > settings.MAX_UPLOAD_REQUEST_SIZE_BYTES:
                raise BadRequestException("The total upload size exceeds the request limit")
            if _content_type_prefix(content_type) != expected_prefix:
                raise BadRequestException(f"Expected {expected_prefix} files for this task")
            object_name = await object_storage.upload(data, filename, content_type)
            uploaded_paths.append(object_name)
            resources.append(
                ResourceFile(
                    task_id=db_task.id,
                    storage_path=object_name,
                    original_name=filename,
                )
            )
        session.add_all(resources)
        await session.commit()
        committed = True
    finally:
        if not committed:
            await session.rollback()
            for object_name in uploaded_paths:
                await object_storage.delete(object_name)

    logger.info(
        "bulk_tasks_created",
        campaign_id=str(task.campaign_id),
        owner_id=str(owner_id),
        task_count=len(tasks),
    )
    return tasks


async def fetch_task_by_id(session: AsyncSession, task_id: UUID, owner_id: UUID):

    result = await session.exec(select(Task).where(Task.id == task_id, Task.owner_id == owner_id))
    task = result.one_or_none()

    if not task:
        raise TaskNotFoundException()

    return task


async def fetch_user_tasks(session: AsyncSession, owner_id: UUID):

    result = await session.exec(select(Task).where(Task.owner_id == owner_id))
    return result.all()


async def list_tasks(
    session: AsyncSession,
    page: int = 1,
    page_size: int = 20,
    reward_min: Decimal | None = None,
    reward_max: Decimal | None = None,
    time_limit_min: int | None = None,
    time_limit_max: int | None = None,
    reward_order: str | None = None,
    time_order: str | None = None,
    content_type: TaskContentType | None = None,
    answer_type: TaskAnswerType | None = None,
    owner_id: UUID | None = None,
    campaign_id: UUID | None = None,
    available_only: bool = False,
    viewer_id: UUID | None = None,
    is_admin: bool = False,
) -> TaskPage:
    filters = []
    if reward_min is not None:
        filters.append(Task.reward >= reward_min)
    if reward_max is not None:
        filters.append(Task.reward <= reward_max)
    if time_limit_min is not None:
        filters.append(Task.time_limit_minutes >= time_limit_min)
    if time_limit_max is not None:
        filters.append(Task.time_limit_minutes <= time_limit_max)
    if content_type is not None:
        filters.append(Task.task_content_type == content_type)
    if answer_type is not None:
        filters.append(Task.task_answer_type == answer_type)
    if owner_id is not None:
        filters.append(Task.owner_id == owner_id)
    if campaign_id is not None:
        filters.append(Task.campaign_id == campaign_id)
    if not is_admin:
        if viewer_id is None:
            filters.append(Campaign.status == CampaignStatus.ACTIVE)
        else:
            filters.append(
                or_(
                    Campaign.client_id == viewer_id,
                    Campaign.status == CampaignStatus.ACTIVE,
                )
            )
    if available_only:
        filters.extend(
            [
                Campaign.status == CampaignStatus.ACTIVE,
                (
                    select(func.count())
                    .select_from(TaskAssignment)
                    .where(
                        col(TaskAssignment.task_id) == col(Task.id),
                        cast(Any, TaskAssignment.status).in_(TASK_SLOT_OCCUPYING_STATUSES),
                        or_(
                            cast(Any, TaskAssignment.status)
                            != TaskAssignmentStatus.RESERVED,
                            TaskAssignment.expires_at > func.now(),
                        ),
                    )
                    .correlate(Task)
                    .scalar_subquery()
                    < Task.required_assignments
                ),
            ]
        )
        if viewer_id is not None:
            worker_assignment_count = (
                select(func.count())
                .select_from(TaskAssignment)
                .where(
                    col(TaskAssignment.task_id) == col(Task.id),
                    TaskAssignment.worker_id == viewer_id,
                    TaskAssignment.status != TaskAssignmentStatus.EXPIRED,
                    or_(
                        TaskAssignment.status != TaskAssignmentStatus.RESERVED,
                        TaskAssignment.expires_at > func.now(),
                    ),
                )
                .correlate(Task)
                .scalar_subquery()
            )
            filters.append(
                or_(
                    Task.owner_id == viewer_id,
                    Task.max_assignments_per_worker.is_(None),
                    worker_assignment_count < Task.max_assignments_per_worker,
                )
            )

    count_query = (
        select(func.count())
        .select_from(Task)
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
    )
    count_result = await session.exec(count_query.where(*filters))
    total = count_result.one()

    order_by = []
    if reward_order == "asc":
        order_by.append(asc(cast(Any, Task.reward)))
    elif reward_order == "desc":
        order_by.append(desc(cast(Any, Task.reward)))
    if time_order == "asc":
        order_by.append(asc(cast(Any, Task.time_limit_minutes)))
    elif time_order == "desc":
        order_by.append(desc(cast(Any, Task.time_limit_minutes)))
    if not order_by:
        order_by.append(Task.id)

    offset = (page - 1) * page_size
    result = await session.exec(
        select(Task, Campaign.title)
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(*filters)
        .order_by(*order_by)
        .offset(offset)
        .limit(page_size)
    )
    pages = (total + page_size - 1) // page_size if total else 0
    items = [
        TaskListItem(**task.model_dump(), campaign_title=campaign_title)
        for task, campaign_title in result.all()
    ]
    return TaskPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )

async def update_task(session: AsyncSession, task_update: TaskUpdate, task_id: UUID, owner_id: UUID):

    result = await session.exec(select(Task).where(Task.id == task_id, Task.owner_id == owner_id))
    db_task = result.one_or_none()

    if not db_task:
        logger.warning("task_update_failed_not_found", task_id=str(task_id), owner_id=str(owner_id))
        raise TaskNotFoundException()

    update_data = task_update.model_dump(exclude_unset=True)

    for key, value in update_data.items():
        setattr(db_task, key, value)

    session.add(db_task)
    await session.commit()
    await session.refresh(db_task)
    logger.info("task_updated", task_id=str(task_id), owner_id=str(owner_id))

    return db_task


async def delete_task(session: AsyncSession, task_id: UUID, owner_id: UUID):

    result = await session.exec(select(Task).where(Task.id == task_id, Task.owner_id == owner_id))
    db_task = result.one_or_none()

    if not db_task:
        logger.warning("task_delete_failed_not_found", task_id=str(task_id), owner_id=str(owner_id))
        raise TaskNotFoundException()

    if db_task.assignments:
        logger.warning("task_delete_rejected_has_assignments", task_id=str(task_id), owner_id=str(owner_id))
        raise TaskAlreadyHaveAssignmentException()

    resources_result = await session.exec(
        select(ResourceFile).where(ResourceFile.task_id == task_id)
    )
    for resource in resources_result.all():
        await object_storage.delete(resource.storage_path)
        await session.delete(resource)

    await session.delete(db_task)
    await session.commit()
    logger.info("task_deleted", task_id=str(task_id), owner_id=str(owner_id))

