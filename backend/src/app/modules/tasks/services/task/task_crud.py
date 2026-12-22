from uuid import UUID

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.exceptions import (
    BadRequestException,
    CampaignIDRequiredException,
    CampaignNotDraft,
    CampaignNotFoundException,
    RewardTooLowException,
    TaskNotFoundException,
    TimeLimitTooShortException,
)
from src.app.core.logger import get_logger
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.Tasks import (
    Task,
    TaskAnswerType,
    TaskBulkCreate,
    TaskContentType,
    TaskCreate,
    TaskUpdate,
)

from src.app.modules.tasks.services.task.task_definition import (
    _task_resource_type_matches,
    _validate_task_definition,
)
from src.app.modules.tasks.services.task.task_listing import list_tasks as list_tasks
from src.app.modules.tasks.services.task.task_deletion import (
    delete_task_and_preserve_assignment_history as delete_task_and_preserve_assignment_history,
    delete_task as delete_task,
    delete_resource_file_preserving_shared_storage as delete_resource_file_preserving_shared_storage,
    deactivate_task as deactivate_task,
)

logger = get_logger(__name__)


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
    if task.source_resource_ids is not None and task.source_task_id is None:
        raise BadRequestException("Source resource selection requires a source task")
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
        if task.source_resource_ids is not None:
            selected_ids = set(task.source_resource_ids)
            if not selected_ids.issubset({resource.id for resource in source_resources}):
                raise BadRequestException("Selected source files do not belong to the source task")
            source_resources = [
                resource for resource in source_resources if resource.id in selected_ids
            ]
        if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
            question_ids = {question["id"] for question in task.data_json["questions"]}
            if any(resource.question_key not in question_ids for resource in source_resources):
                raise BadRequestException("Source files must belong to questionnaire questions")
            if len({resource.question_key for resource in source_resources}) != len(source_resources):
                raise BadRequestException("Each question may have at most one reference file")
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
    if (
        task.time_limit_minutes is not None
        and task.time_limit_minutes < settings.MIN_TASK_TIME_LIMIT_MINUTES
    ):
        raise TimeLimitTooShortException()

    data = task.model_dump(exclude={"owner_id", "source_task_id", "source_resource_ids"})
    db_task = Task(**data)
    db_task.owner_id = owner_id
    session.add(db_task)
    await session.flush()
    session.add_all(
        [
            ResourceFile(
                task_id=db_task.id,
                question_key=(
                    resource.question_key
                    if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE
                    else None
                ),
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
    if task.source_task_id is not None or task.source_resource_ids is not None:
        raise BadRequestException("Bulk task creation cannot clone a source task")
    if task.task_content_type == TaskContentType.TEXT:
        raise BadRequestException("Bulk tasks require image, audio, or video content")
    if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
        raise BadRequestException("Bulk task creation does not support questionnaires")

    campaign_result = await session.exec(
        select(Campaign)
        .where(
            Campaign.id == task.campaign_id,
            Campaign.requester_id == owner_id,
        )
        .with_for_update()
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
            **task.model_dump(
                exclude={"owner_id", "file_count", "source_task_id", "source_resource_ids"}
            ),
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

    result = await session.exec(
        select(Task).where(Task.id == task_id, Task.owner_id == owner_id)
    )
    task = result.one_or_none()

    if not task:
        raise TaskNotFoundException()

    return task


async def fetch_user_tasks(session: AsyncSession, owner_id: UUID):

    result = await session.exec(select(Task).where(Task.owner_id == owner_id))
    return result.all()


async def update_task(
    session: AsyncSession, task_update: TaskUpdate, task_id: UUID, owner_id: UUID
):

    result = await session.exec(
        select(Task, col(Campaign.status))
        .join(Campaign, col(Task.campaign_id) == col(Campaign.id))
        .where(
            Task.id == task_id,
            Task.owner_id == owner_id,
            Campaign.requester_id == owner_id,
        )
        .with_for_update()
    )
    task_row = result.one_or_none()

    if not task_row:
        logger.warning(
            "task_update_failed_not_found", task_id=str(task_id), owner_id=str(owner_id)
        )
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
    if "task_content_type" in update_data or (
        "data_json" in update_data
        and task_definition.task_answer_type == TaskAnswerType.QUESTIONNAIRE
    ):
        resources_result = await session.exec(
            select(ResourceFile).where(ResourceFile.task_id == db_task.id)
        )
        resources = list(resources_result.all())
        if "task_content_type" in update_data and any(
            not _task_resource_type_matches(
                task_definition.task_content_type,
                resource.content_type or "",
            )
            for resource in resources
        ):
            raise BadRequestException(
                "The new content type is incompatible with the task's uploaded files"
            )
        if task_definition.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
            question_ids = {
                question["id"] for question in task_definition.data_json["questions"]
            }
            if any(
                resource.question_key is not None
                and resource.question_key not in question_ids
                for resource in resources
            ):
                raise BadRequestException(
                    "A question with reference media cannot be removed"
                )

    for key, value in update_data.items():
        setattr(db_task, key, value)

    session.add(db_task)
    await session.commit()
    await session.refresh(db_task)
    logger.info("task_updated", task_id=str(task_id), owner_id=str(owner_id))

    return db_task
