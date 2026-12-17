from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import (
    BadRequestException,
)
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignStatus,
)
from src.app.modules.finance.services.transaction_service import (
    release_funds,
)
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task

from src.app.modules.campaigns.services.campaign_budget import (
    _release_campaign_budget_to,
)


async def release_assignment_reserve_if_campaign_stopped(
    session: AsyncSession,
    assignment: TaskAssignment,
    previous_status: TaskAssignmentStatus,
) -> None:
    if (
        previous_status not in OPEN_ASSIGNMENT_STATUSES
        or assignment.status
        not in {
            TaskAssignmentStatus.REJECTED,
            TaskAssignmentStatus.EXPIRED,
        }
        or assignment.task_id is None
    ):
        return

    result = await session.exec(
        select(Task, Campaign)
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(Task.id == assignment.task_id)
        .with_for_update()
    )
    row = result.one_or_none()
    if row is None:
        return
    task, campaign = row
    if campaign.status not in {CampaignStatus.PAUSED, CampaignStatus.ENDING}:
        return

    reward = Decimal(task.reward)
    if reward > Decimal(campaign.locked_budget):
        raise BadRequestException(
            "Campaign funds are insufficient to settle the expired assignment"
        )
    await release_funds(
        session,
        campaign.requester_id,
        reward,
        description=f"Release funds for closed assignment {assignment.id}",
        commit=False,
    )
    campaign.locked_budget = Decimal(campaign.locked_budget) - reward
    session.add(campaign)


async def advance_campaign_lifecycle(
    session: AsyncSession,
    now: datetime,
) -> int:
    result = await session.exec(
        select(Campaign)
        .where(
            Campaign.status.in_(
                {CampaignStatus.ACTIVE, CampaignStatus.ENDING, CampaignStatus.PAUSED}
            ),
        )
        .with_for_update()
    )
    finished_count = 0
    for campaign in result.all():
        if (
            campaign.status == CampaignStatus.PAUSED
            and campaign.requester_id != SYSTEM_USER_ID
        ):
            continue
        tasks_result = await session.exec(
            select(Task).where(Task.campaign_id == campaign.id)
        )
        tasks = list(tasks_result.all())
        if not tasks and campaign.requester_id != SYSTEM_USER_ID:
            continue

        task_ids = [task.id for task in tasks]
        assignments_result = await session.exec(
            select(TaskAssignment).where(TaskAssignment.task_id.in_(task_ids))
        )
        assignments = list(assignments_result.all())
        open_assignments = [
            assignment
            for assignment in assignments
            if assignment.status in OPEN_ASSIGNMENT_STATUSES
        ]
        if open_assignments:
            continue

        if campaign.status == CampaignStatus.ACTIVE:
            accepted_counts: dict[UUID, int] = {}
            for assignment in assignments:
                if assignment.status == TaskAssignmentStatus.ACCEPTED:
                    accepted_counts[assignment.task_id] = (
                        accepted_counts.get(assignment.task_id, 0) + 1
                    )
            if any(
                task.active
                and accepted_counts.get(task.id, 0) < task.required_assignments
                for task in tasks
            ):
                continue

        await _release_campaign_budget_to(
            session,
            campaign,
            Decimal(0),
            f"Release remaining funds for finished campaign {campaign.id}",
        )
        campaign.status = CampaignStatus.FINISHED
        campaign.completed_at = now
        session.add(campaign)
        finished_count += 1

    if finished_count:
        await session.commit()
    return finished_count
