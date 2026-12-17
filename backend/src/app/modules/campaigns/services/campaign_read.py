from typing import Any, cast
from uuid import UUID

from sqlalchemy.orm import selectinload
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.exceptions import (
    CampaignNotFoundException,
)
from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignRead,
    CampaignStatus,
    WorkerCampaignView,
)
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task
from src.app.modules.tasks.services.stats import fetch_public_campaign_stats


async def _campaign_read(
    session: AsyncSession,
    campaign: Campaign,
) -> CampaignRead:
    response = CampaignRead.model_validate(campaign)
    if campaign.status not in {CampaignStatus.PAUSED, CampaignStatus.ENDING}:
        return response

    pending_result = await session.exec(
        select(func.count())
        .select_from(TaskAssignment)
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            Task.campaign_id == campaign.id,
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
    )
    pending_count = pending_result.one()
    estimate = None
    if pending_count:
        reserved_result = await session.exec(
            select(func.count())
            .select_from(TaskAssignment)
            .join(Task, col(Task.id) == col(TaskAssignment.task_id))
            .where(
                Task.campaign_id == campaign.id,
                TaskAssignment.status == TaskAssignmentStatus.RESERVED,
            )
        )
        if reserved_result.one() == pending_count:
            estimate_result = await session.exec(
                select(func.max(TaskAssignment.expires_at))
                .select_from(TaskAssignment)
                .join(Task, col(Task.id) == col(TaskAssignment.task_id))
                .where(
                    Task.campaign_id == campaign.id,
                    TaskAssignment.status == TaskAssignmentStatus.RESERVED,
                )
            )
            estimate = estimate_result.one()

    return response.model_copy(
        update={
            "pause_pending_assignments": pending_count,
            "pause_estimated_at": estimate,
            "ending_pending_assignments": (
                pending_count if campaign.status == CampaignStatus.ENDING else 0
            ),
        }
    )


async def fetch_worker_campaign_view(
    session: AsyncSession,
    campaign_id: UUID,
) -> WorkerCampaignView:
    result = await session.exec(
        select(Campaign)
        .options(
            selectinload(cast(Any, Campaign.requester)).selectinload(
                cast(Any, User.quality_metric)
            )
        )
        .where(
            Campaign.id == campaign_id,
            Campaign.status == CampaignStatus.ACTIVE,
            Campaign.pause_requested_at.is_(None),
        )
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()

    creator = campaign.requester
    ranking = creator.quality_metric
    creator_rank = (
        ranking.rejection_rate
        if ranking is not None
        and ranking.total_tasks >= settings.MIN_RANKING_TASK_NUMBER
        and not ranking.blocked
        else None
    )
    stats = await fetch_public_campaign_stats(session, campaign_id)
    return WorkerCampaignView(
        campaign_id=campaign.id,
        title=campaign.title,
        description=campaign.description,
        creator_username=creator.username,
        creator_rejection_rate=creator_rank,
        stats=stats,
    )
