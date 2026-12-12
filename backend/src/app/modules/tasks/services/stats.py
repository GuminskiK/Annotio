from collections.abc import Sequence
from typing import Any, cast
from uuid import UUID

from sqlmodel import func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import CampaignNotFoundException, TaskNotFoundException
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.Stats import CampaignStats, TaskStats
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment, TaskAssignmentStatus
from src.app.modules.tasks.models.Tasks import Task
from src.app.core.logger import get_logger

logger = get_logger(__name__)


def _count_by_status(rows: Sequence[tuple[Any, int]]) -> dict[TaskAssignmentStatus, int]:
    return {TaskAssignmentStatus(status): count for status, count in rows}


async def _assignment_status_counts(
    session: AsyncSession,
    task_id: UUID | None = None,
    campaign_id: UUID | None = None,
) -> dict[TaskAssignmentStatus, int]:
    filters = []
    if task_id is not None:
        filters.append(TaskAssignment.task_id == task_id)
    if campaign_id is not None:
        filters.append(Task.campaign_id == campaign_id)

    query = select(
        TaskAssignment.status,
        func.count(cast(Any, TaskAssignment.id)),
    ).select_from(TaskAssignment)
    if campaign_id is not None:
        query = query.join(
            Task,
            cast(Any, Task.id) == cast(Any, TaskAssignment.task_id),
        )

    result = await session.exec(
        query.where(*filters).group_by(cast(Any, TaskAssignment.status))
    )
    return _count_by_status(result.all())


def _status_count(
    counts: dict[TaskAssignmentStatus, int],
    status: TaskAssignmentStatus,
) -> int:
    return counts.get(status, 0)


async def fetch_task_stats(session: AsyncSession, task_id: UUID, user_id: UUID) -> TaskStats:
    result = await session.exec(
        select(Task).where(Task.id == task_id, Task.owner_id == user_id)
    )
    task = result.one_or_none()
    if task is None:
        logger.warning("task_stats_failed_not_found", task_id=str(task_id), user_id=str(user_id))
        raise TaskNotFoundException()

    counts = await _assignment_status_counts(session, task_id=task_id)
    accepted = _status_count(counts, TaskAssignmentStatus.ACCEPTED)

    return TaskStats(
        task_id=task.id,
        campaign_id=task.campaign_id,
        required_assignments=task.required_assignments,
        accepted_assignments=accepted,
        submitted_assignments=_status_count(counts, TaskAssignmentStatus.SUBMITTED),
        rejected_assignments=_status_count(counts, TaskAssignmentStatus.REJECTED),
        reserved_assignments=_status_count(counts, TaskAssignmentStatus.RESERVED),
        expired_assignments=_status_count(counts, TaskAssignmentStatus.EXPIRED),
        progress_percentage=(accepted / task.required_assignments * 100)
        if task.required_assignments > 0
        else 0,
    )


async def fetch_campaign_stats(session: AsyncSession, campaign_id: UUID, user_id: UUID) -> CampaignStats:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.requester_id == user_id,
        )
    )
    if campaign_result.one_or_none() is None:
        logger.warning("campaign_stats_failed_not_found", campaign_id=str(campaign_id), user_id=str(user_id))
        raise CampaignNotFoundException()

    return await _build_campaign_stats(session, campaign_id)


async def fetch_public_campaign_stats(
    session: AsyncSession,
    campaign_id: UUID,
) -> CampaignStats:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.status == CampaignStatus.ACTIVE,
            Campaign.pause_requested_at.is_(None),
        )
    )
    if campaign_result.one_or_none() is None:
        raise CampaignNotFoundException()

    return await _build_campaign_stats(session, campaign_id)


async def _build_campaign_stats(
    session: AsyncSession,
    campaign_id: UUID,
) -> CampaignStats:
    total_tasks_result = await session.exec(
        select(func.count(cast(Any, Task.id))).where(Task.campaign_id == campaign_id)
    )
    total_required_result = await session.exec(
        select(func.coalesce(func.sum(Task.required_assignments), 0)).where(
            Task.campaign_id == campaign_id
        )
    )
    total_tasks = total_tasks_result.one()
    total_required = total_required_result.one()

    counts = await _assignment_status_counts(session, campaign_id=campaign_id)
    accepted = _status_count(counts, TaskAssignmentStatus.ACCEPTED)

    return CampaignStats(
        campaign_id=campaign_id,
        total_tasks=total_tasks,
        total_required_assignments=total_required,
        total_accepted_assignments=accepted,
        total_submitted_assignments=_status_count(counts, TaskAssignmentStatus.SUBMITTED),
        total_reserved_assignments=_status_count(counts, TaskAssignmentStatus.RESERVED),
        total_rejected_assignments=_status_count(counts, TaskAssignmentStatus.REJECTED),
        total_expired_assignments=_status_count(counts, TaskAssignmentStatus.EXPIRED),
        overall_progress_percentage=(accepted / total_required * 100)
        if total_required > 0
        else 0,
    )
