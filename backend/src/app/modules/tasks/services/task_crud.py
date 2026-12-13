import hashlib
import secrets
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from sqlalchemy import asc, desc, or_
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.exceptions import (
    BadRequestException,
    CampaignIDRequiredException,
    CampaignNotDraft,
    CampaignNotFoundException,
    ConflictException,
    RewardTooLowException,
    TaskNotFoundException,
    TimeLimitTooShortException,
)
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TASK_SLOT_OCCUPYING_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
    TaskAnswerType,
    TaskBulkCreate,
    TaskContentType,
    TaskCreate,
    TaskListItem,
    TaskPage,
    TaskUpdate,
)

logger = get_logger(__name__)


def _validate_task_definition(task: TaskCreate) -> None:
    is_questionnaire_answer = task.task_answer_type == TaskAnswerType.QUESTIONNAIRE
    is_questionnaire_content = task.task_content_type == TaskContentType.QUESTIONNAIRE
    if is_questionnaire_answer != is_questionnaire_content:
        raise BadRequestException(
            "Questionnaire content and response types must be used together"
        )

    if task.task_answer_type == TaskAnswerType.ANNOTATION:
        if task.task_content_type not in {
            TaskContentType.IMAGE,
            TaskContentType.AUDIO,
            TaskContentType.VIDEO,
        }:
            raise BadRequestException("Annotation tasks require image, audio, or video content")
        labels = task.data_json.get("annotation_labels")
        if (
            not isinstance(labels, list)
            or not labels
            or len(labels) > 100
            or any(
                not isinstance(label, str)
                or not label.strip()
                or len(label) > 100
                for label in labels
            )
            or len(set(labels)) != len(labels)
        ):
            raise BadRequestException(
                "Annotation tasks need 1-100 unique labels of at most 100 characters"
            )
        return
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


def _task_resource_type_matches(
    task_content_type: TaskContentType,
    content_type: str,
) -> bool:
    content_prefix = _content_type_prefix(content_type)
    if task_content_type == TaskContentType.QUESTIONNAIRE:
        return content_prefix in {"image", "video"}
    return (
        task_content_type != TaskContentType.TEXT
        and content_prefix == task_content_type.value
    )


async def create_task(session: AsyncSession, task: TaskCreate, owner_id: UUID):

    _validate_task_definition(task)
    if task.campaign_id is None:
        raise CampaignIDRequiredException()

    campaign_result = await session.exec(
        select(Campaign)
        .where(Campaign.id == task.campaign_id, Campaign.requester_id == owner_id)
        .with_for_update()
    )
    campaign = campaign_result.one_or_none()

    if campaign is None:
        raise CampaignNotFoundException()

    if campaign.requester_id != owner_id:
        raise CampaignNotFoundException()

    if campaign.status not in {CampaignStatus.DRAFT, CampaignStatus.PAUSED}:
        raise CampaignNotDraft()

    source_resources: list[ResourceFile] = []
    if task.source_task_id is not None:
        source_result = await session.exec(
            select(Task)
            .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
            .where(
                Task.id == task.source_task_id,
                Task.owner_id == owner_id,
                Campaign.requester_id == owner_id,
            )
            .with_for_update()
        )
        source_task = source_result.one_or_none()
        if source_task is None:
            raise TaskNotFoundException()
        resources_result = await session.exec(
            select(ResourceFile).where(ResourceFile.task_id == source_task.id)
        )
        source_resources = list(resources_result.all())
        if any(
            not _task_resource_type_matches(
                task.task_content_type,
                resource.content_type or "",
            )
            for resource in source_resources
        ):
            raise BadRequestException(
                "The source task contains files incompatible with the new task type"
            )

    if task.reward is not None and task.reward < settings.MIN_REWARD_AMOUNT:
        raise RewardTooLowException()
    if task.time_limit_minutes is not None and task.time_limit_minutes < settings.MIN_TASK_TIME_LIMIT_MINUTES:
        raise TimeLimitTooShortException()
    
    data = task.model_dump(exclude={"owner_id", "source_task_id"})
    db_task = Task(**data)
    db_task.owner_id = owner_id
    session.add(db_task)
    await session.flush()
    session.add_all(
        [
            ResourceFile(
                task_id=db_task.id,
                storage_path=resource.storage_path,
                original_name=resource.original_name,
                content_type=resource.content_type,
                size_bytes=resource.size_bytes,
                retention_period=resource.retention_period,
            )
            for resource in source_resources
        ]
    )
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


async def create_bulk_tasks(
    session: AsyncSession,
    task: TaskBulkCreate,
    owner_id: UUID,
) -> list[Task]:
    _validate_task_definition(task)
    if task.source_task_id is not None:
        raise BadRequestException("Bulk task creation cannot clone a source task")
    if task.task_content_type == TaskContentType.TEXT:
        raise BadRequestException("Bulk tasks require image, audio, or video content")
    if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
        raise BadRequestException("Bulk task creation does not support questionnaires")

    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == task.campaign_id,
            Campaign.requester_id == owner_id,
        ).with_for_update()
    )
    campaign = campaign_result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status not in {CampaignStatus.DRAFT, CampaignStatus.PAUSED}:
        raise CampaignNotDraft()
    if task.reward < settings.MIN_REWARD_AMOUNT:
        raise RewardTooLowException()
    if task.time_limit_minutes < settings.MIN_TASK_TIME_LIMIT_MINUTES:
        raise TimeLimitTooShortException()

    tasks = [
        Task(
            **task.model_dump(exclude={"owner_id", "file_count"}),
            owner_id=owner_id,
        )
        for _ in range(task.file_count)
    ]
    session.add_all(tasks)
    await session.commit()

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
            filters.extend(
                [
                    Campaign.status == CampaignStatus.ACTIVE,
                    Campaign.pause_requested_at.is_(None),
                    Task.active.is_(True),
                ]
            )
        else:
            filters.append(
                or_(
                    Campaign.requester_id == viewer_id,
                    (
                        (Campaign.status == CampaignStatus.ACTIVE)
                        & Campaign.pause_requested_at.is_(None)
                        & Task.active.is_(True)
                    ),
                )
            )
    if available_only:
        filters.extend(
            [
                Campaign.status == CampaignStatus.ACTIVE,
                Campaign.pause_requested_at.is_(None),
                Task.active.is_(True),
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
            filters.append(col(Task.owner_id) != viewer_id)
            worker_assignment_count = (
                select(func.count())
                .select_from(TaskAssignment)
                .where(
                    col(TaskAssignment.task_id) == col(Task.id),
                    col(TaskAssignment.worker_id) == viewer_id,
                    col(TaskAssignment.status) != TaskAssignmentStatus.EXPIRED,
                    or_(
                        col(TaskAssignment.status) != TaskAssignmentStatus.RESERVED,
                        col(TaskAssignment.expires_at) > func.now(),
                    ),
                )
                .correlate(Task)
                .scalar_subquery()
            )
            worker_reserved_count = (
                select(func.count())
                .select_from(TaskAssignment)
                .where(
                    col(TaskAssignment.task_id) == col(Task.id),
                    col(TaskAssignment.worker_id) == viewer_id,
                    col(TaskAssignment.status) == TaskAssignmentStatus.RESERVED,
                    col(TaskAssignment.expires_at) > func.now(),
                )
                .correlate(Task)
                .scalar_subquery()
            )
            filters.append(
                or_(
                    col(Task.max_assignments_per_worker).is_(None),
                    worker_assignment_count < col(Task.max_assignments_per_worker),
                )
            )
            filters.append(worker_reserved_count == 0)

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

    result = await session.exec(
        select(Task, col(Campaign.status))
        .join(Campaign, col(Task.campaign_id) == col(Campaign.id))
        .where(Task.id == task_id, Task.owner_id == owner_id, Campaign.requester_id == owner_id)
        .with_for_update()
    )
    task_row = result.one_or_none()

    if not task_row:
        logger.warning("task_update_failed_not_found", task_id=str(task_id), owner_id=str(owner_id))
        raise TaskNotFoundException()
    db_task, campaign_status = task_row
    if campaign_status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    update_data = task_update.model_dump(exclude_unset=True)
    task_definition = TaskCreate(
        campaign_id=db_task.campaign_id,
        owner_id=owner_id,
        data_json=update_data.get("data_json", db_task.data_json),
        reward=update_data.get("reward", db_task.reward),
        required_assignments=update_data.get(
            "required_assignments",
            db_task.required_assignments,
        ),
        max_assignments_per_worker=update_data.get(
            "max_assignments_per_worker",
            db_task.max_assignments_per_worker,
        ),
        time_limit_minutes=update_data.get(
            "time_limit_minutes",
            db_task.time_limit_minutes,
        ),
        task_content_type=update_data.get(
            "task_content_type",
            db_task.task_content_type,
        ),
        task_answer_type=update_data.get(
            "task_answer_type",
            db_task.task_answer_type,
        ),
    )
    _validate_task_definition(task_definition)
    if "task_content_type" in update_data:
        resources_result = await session.exec(
            select(ResourceFile).where(ResourceFile.task_id == db_task.id)
        )
        if any(
            not _task_resource_type_matches(
                task_definition.task_content_type,
                resource.content_type,
            )
            for resource in resources_result.all()
        ):
            raise BadRequestException(
                "The new content type is incompatible with the task's uploaded files"
            )

    for key, value in update_data.items():
        setattr(db_task, key, value)

    session.add(db_task)
    await session.commit()
    await session.refresh(db_task)
    logger.info("task_updated", task_id=str(task_id), owner_id=str(owner_id))

    return db_task


async def delete_task_and_preserve_assignment_history(
    session: AsyncSession,
    task: Task,
) -> None:
    assignment_result = await session.exec(
        select(TaskAssignment).where(TaskAssignment.task_id == task.id)
    )
    assignments = list(assignment_result.all())
    if any(
        assignment.status in OPEN_ASSIGNMENT_STATUSES
        for assignment in assignments
    ):
        raise ConflictException(
            "A task cannot be deleted while assignments are still open"
        )
    assignment_ids = [assignment.id for assignment in assignments]
    for assignment in assignments:
        if assignment.task_title is None:
            assignment.task_title = str(
                (task.data_json or {}).get("instruction") or "Task bez tytułu"
            )
        assignment.task_id = None
        assignment.result_data_json = None
        assignment.token = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
        session.add(assignment)

    if assignment_ids:
        response_files_result = await session.exec(
            select(AssignmentResponseFile).where(
                AssignmentResponseFile.assignment_id.in_(assignment_ids)
            )
        )
        for response_file in response_files_result.all():
            await object_storage.delete(response_file.storage_path)
            await session.delete(response_file)

    uploads_filters = [FileUploadSession.task_id == task.id]
    if assignment_ids:
        uploads_filters.append(FileUploadSession.assignment_id.in_(assignment_ids))
    uploads_result = await session.exec(
        select(FileUploadSession).where(or_(*uploads_filters))
    )
    for upload in uploads_result.all():
        if upload.status == "pending":
            await object_storage.abort_multipart_upload(
                upload.storage_path,
                upload.multipart_upload_id,
            )
        await session.delete(upload)

    resources_result = await session.exec(
        select(ResourceFile).where(ResourceFile.task_id == task.id)
    )
    for resource in resources_result.all():
        await delete_resource_file_preserving_shared_storage(session, resource)

    await session.delete(task)


async def delete_task(session: AsyncSession, task_id: UUID, owner_id: UUID):
    result = await session.exec(
        select(Task, Campaign.status)
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(
            Task.id == task_id,
            Task.owner_id == owner_id,
            Campaign.requester_id == owner_id,
        )
        .with_for_update()
    )
    task_row = result.one_or_none()
    if task_row is None:
        logger.warning("task_delete_failed_not_found", task_id=str(task_id), owner_id=str(owner_id))
        raise TaskNotFoundException()

    db_task, campaign_status = task_row
    if campaign_status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    await delete_task_and_preserve_assignment_history(session, db_task)
    await session.commit()
    logger.info("task_deleted", task_id=str(task_id), owner_id=str(owner_id))


async def delete_resource_file_preserving_shared_storage(
    session: AsyncSession,
    resource: ResourceFile,
) -> None:
    storage_path = resource.storage_path
    await session.delete(resource)
    await session.flush()
    references_result = await session.exec(
        select(func.count())
        .select_from(ResourceFile)
        .where(ResourceFile.storage_path == storage_path)
    )
    if references_result.one() == 0:
        await object_storage.delete(storage_path)


async def deactivate_task(
    session: AsyncSession,
    task_id: UUID,
    owner_id: UUID,
) -> Task:
    result = await session.exec(
        select(Task, col(Campaign.status))
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(
            Task.id == task_id,
            Task.owner_id == owner_id,
            Campaign.requester_id == owner_id,
        )
        .with_for_update()
    )
    task_row = result.one_or_none()
    if task_row is None:
        raise TaskNotFoundException()
    task, campaign_status = task_row
    if campaign_status != CampaignStatus.PAUSED:
        raise CampaignNotDraft()
    if not task.active:
        return task
    task.active = False
    session.add(task)
    pending_uploads_result = await session.exec(
        select(FileUploadSession).where(
            FileUploadSession.task_id == task.id,
            FileUploadSession.purpose == "task_resource",
            FileUploadSession.status == "pending",
        )
    )
    for upload in pending_uploads_result.all():
        await object_storage.abort_multipart_upload(
            upload.storage_path,
            upload.multipart_upload_id,
        )
        await session.delete(upload)
    await session.commit()
    await session.refresh(task)
    logger.info("task_deactivated", task_id=str(task_id), owner_id=str(owner_id))
    return task

