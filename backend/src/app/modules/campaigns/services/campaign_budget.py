from decimal import Decimal
from uuid import UUID

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import (
    BadRequestException,
    ConflictException,
)
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
)
from src.app.modules.finance.services.transaction_service import (
    release_funds,
)
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
)
from src.app.modules.tasks.models.Tasks import Task, TaskContentType


async def _campaign_open_assignment_budget(
    session: AsyncSession,
    campaign_id: UUID,
) -> Decimal:
    result = await session.exec(
        select(Task.reward, func.count(TaskAssignment.id))
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            Task.campaign_id == campaign_id,
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
        .group_by(Task.id, Task.reward)
    )
    return sum(
        (
            Decimal(reward) * assignment_count
            for reward, assignment_count in result.all()
        ),
        start=Decimal(0),
    )


async def _release_campaign_budget_to(
    session: AsyncSession,
    campaign: Campaign,
    retained_amount: Decimal,
    description: str,
) -> None:
    locked_budget = Decimal(campaign.locked_budget)
    if retained_amount > locked_budget:
        raise BadRequestException(
            "Campaign funds are insufficient to cover open assignments"
        )
    amount_to_release = locked_budget - retained_amount
    if amount_to_release > 0:
        await release_funds(
            session,
            campaign.requester_id,
            amount_to_release,
            description=description,
            commit=False,
        )
    campaign.locked_budget = retained_amount
    session.add(campaign)


async def _validate_campaign_tasks_ready(
    session: AsyncSession,
    campaign_id: UUID,
) -> list[Task]:
    task_result = await session.exec(
        select(Task).where(Task.campaign_id == campaign_id)
    )
    tasks = list(task_result.all())
    active_tasks = [task for task in tasks if task.active]
    if not active_tasks:
        raise BadRequestException(
            "A campaign needs at least one active task before publishing"
        )

    for task in active_tasks:
        if task.task_content_type in {
            TaskContentType.IMAGE,
            TaskContentType.VIDEO,
            TaskContentType.AUDIO,
        }:
            resource_result = await session.exec(
                select(func.count())
                .select_from(ResourceFile)
                .where(ResourceFile.task_id == task.id)
            )
            if resource_result.one() == 0:
                raise BadRequestException(
                    f"Task {task.id} needs at least one uploaded media file"
                )

    pending_upload_result = await session.exec(
        select(func.count())
        .select_from(FileUploadSession)
        .join(Task, col(Task.id) == col(FileUploadSession.task_id))
        .where(
            Task.campaign_id == campaign_id,
            FileUploadSession.purpose == "task_resource",
            FileUploadSession.status == "pending",
        )
    )
    if pending_upload_result.one():
        raise ConflictException(
            "A campaign cannot be published while task files are uploading"
        )
    return active_tasks
