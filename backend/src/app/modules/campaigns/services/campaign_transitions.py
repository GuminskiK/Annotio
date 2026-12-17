from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from sqlalchemy.orm import selectinload
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import (
    CampaignNotDraft,
    CampaignNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignRead,
    CampaignStatus,
)
from src.app.modules.finance.services.transaction_service import (
    lock_funds,
)
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task

from src.app.modules.campaigns.services.campaign_budget import (
    _campaign_open_assignment_budget,
    _release_campaign_budget_to,
    _validate_campaign_tasks_ready,
)
from src.app.modules.campaigns.services.campaign_read import _campaign_read

logger = get_logger(__name__)


async def activate_campaign(
    session: AsyncSession, campaign_id: UUID, requester_id: UUID
):
    result = await session.exec(
        select(Campaign)
        .options(selectinload(Campaign.tasks))
        .where(Campaign.id == campaign_id, Campaign.requester_id == requester_id)
        .with_for_update()
    )
    campaign = result.one_or_none()

    if not campaign:
        logger.warning(
            "campaign_activation_failed_not_found",
            campaign_id=str(campaign_id),
            requester_id=str(requester_id),
        )
        raise CampaignNotFoundException()

    if campaign.requester_id != requester_id:
        raise CampaignNotFoundException()

    if campaign.status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    active_tasks = await _validate_campaign_tasks_ready(session, campaign.id)

    required_budget = sum(
        (task.reward * task.required_assignments for task in active_tasks),
        start=Decimal(0),
    )
    if required_budget > 0:
        await lock_funds(
            session=session,
            user_id=campaign.requester_id,
            amount=required_budget,
            reference_id=campaign.id,
            commit=False,
        )

    campaign.status = CampaignStatus.ACTIVE
    campaign.locked_budget = required_budget
    session.add(campaign)
    await session.commit()
    await session.refresh(campaign)
    logger.info(
        "campaign_activated",
        campaign_id=str(campaign.id),
        requester_id=str(requester_id),
        locked_budget=str(required_budget),
    )

    return await _campaign_read(session, campaign)


async def pause_campaign(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
) -> CampaignRead:
    result = await session.exec(
        select(Campaign)
        .where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
        .with_for_update()
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status != CampaignStatus.ACTIVE:
        raise CampaignNotDraft()

    now = datetime.now(timezone.utc)
    campaign.status = CampaignStatus.PAUSED
    campaign.pause_requested_at = now
    campaign.paused_at = now
    open_budget = await _campaign_open_assignment_budget(session, campaign.id)
    await _release_campaign_budget_to(
        session,
        campaign,
        open_budget,
        f"Release unused funds for paused campaign {campaign.id}",
    )
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_read(session, campaign)


async def resume_campaign(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
) -> CampaignRead:
    result = await session.exec(
        select(Campaign)
        .options(selectinload(cast(Any, Campaign.tasks)))
        .where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
        .with_for_update()
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status != CampaignStatus.PAUSED:
        raise CampaignNotDraft()
    active_tasks = await _validate_campaign_tasks_ready(session, campaign.id)
    tasks_result = await session.exec(
        select(Task).where(Task.campaign_id == campaign.id)
    )
    tasks = list(tasks_result.all())
    task_ids = [task.id for task in tasks]
    accepted_result = await session.exec(
        select(TaskAssignment.task_id, func.count())
        .where(
            TaskAssignment.task_id.in_(task_ids),
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
        )
        .group_by(TaskAssignment.task_id)
    )
    accepted_counts = dict(accepted_result.all())
    open_counts_result = await session.exec(
        select(TaskAssignment.task_id, func.count())
        .where(
            TaskAssignment.task_id.in_(task_ids),
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
        .group_by(TaskAssignment.task_id)
    )
    open_counts = dict(open_counts_result.all())
    active_task_ids = {task.id for task in active_tasks}
    required_budget = sum(
        (
            task.reward
            * (
                max(
                    task.required_assignments - accepted_counts.get(task.id, 0),
                    open_counts.get(task.id, 0),
                )
                if task.id in active_task_ids
                else open_counts.get(task.id, 0)
            )
            for task in tasks
        ),
        start=Decimal(0),
    )
    additional_budget = required_budget - Decimal(campaign.locked_budget)
    if additional_budget > 0:
        await lock_funds(
            session=session,
            user_id=campaign.requester_id,
            amount=additional_budget,
            description=f"Lock funds for resumed campaign {campaign.id}",
            commit=False,
        )
    elif additional_budget < 0:
        await _release_campaign_budget_to(
            session,
            campaign,
            required_budget,
            f"Release excess funds for resumed campaign {campaign.id}",
        )
    campaign.status = CampaignStatus.ACTIVE
    campaign.locked_budget = required_budget
    campaign.pause_requested_at = None
    campaign.paused_at = None
    session.add(campaign)
    await session.commit()
    await session.refresh(campaign)
    logger.info(
        "campaign_resumed",
        campaign_id=str(campaign.id),
        requester_id=str(requester_id),
        locked_budget=str(required_budget),
    )
    return await _campaign_read(session, campaign)


async def end_campaign(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
) -> CampaignRead:
    result = await session.exec(
        select(Campaign)
        .where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
        .with_for_update()
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status != CampaignStatus.PAUSED:
        raise CampaignNotDraft()

    campaign.status = CampaignStatus.ENDING
    open_budget = await _campaign_open_assignment_budget(session, campaign.id)
    await _release_campaign_budget_to(
        session,
        campaign,
        open_budget,
        f"Release unused funds for ending campaign {campaign.id}",
    )
    pending_count_result = await session.exec(
        select(func.count())
        .select_from(TaskAssignment)
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            Task.campaign_id == campaign.id,
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
    )
    if pending_count_result.one() == 0:
        campaign.status = CampaignStatus.FINISHED
        campaign.completed_at = datetime.now(timezone.utc)
    session.add(campaign)
    await session.commit()
    await session.refresh(campaign)
    logger.info(
        "campaign_ending_requested",
        campaign_id=str(campaign.id),
        requester_id=str(requester_id),
        status=campaign.status.value,
    )
    return await _campaign_read(session, campaign)
