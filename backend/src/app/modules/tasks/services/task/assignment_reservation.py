from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID

from sqlalchemy import desc, or_
from sqlmodel import func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    BadRequestException,
    TaskAlreadyReservedException,
    TaskNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.TaskAssignments import (
    TASK_SLOT_OCCUPYING_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
)

logger = get_logger(__name__)


async def reserve_task(
    session: AsyncSession,
    task_id: UUID,
    worker_id: UUID,
) -> TaskAssignment:
    campaign_result = await session.exec(
        select(Campaign)
        .join(Task, Task.campaign_id == Campaign.id)
        .where(Task.id == task_id)
        .with_for_update()
    )
    campaign = campaign_result.one_or_none()
    if (
        campaign is None
        or campaign.status != CampaignStatus.ACTIVE
        or campaign.pause_requested_at is not None
    ):
        logger.warning(
            "task_reservation_failed_campaign_not_active",
            task_id=str(task_id),
            worker_id=str(worker_id),
        )
        raise TaskNotFoundException()

    task_result = await session.exec(
        select(Task).where(Task.id == task_id).with_for_update()
    )

    task = task_result.one_or_none()

    if task is None or not task.active:
        logger.warning(
            "task_reservation_failed_task_not_found",
            task_id=str(task_id),
            worker_id=str(worker_id),
        )
        raise TaskNotFoundException()

    existing_result = await session.exec(
        select(TaskAssignment)
        .where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.worker_id == worker_id,
            TaskAssignment.status == TaskAssignmentStatus.RESERVED,
            TaskAssignment.expires_at > func.now(),
        )
        .order_by(desc(TaskAssignment.reserved_at))
        .limit(1)
    )
    existing_assignment = existing_result.one_or_none()
    if existing_assignment is not None:
        logger.info(
            "task_reservation_reused",
            assignment_id=str(existing_assignment.id),
            task_id=str(task_id),
            worker_id=str(worker_id),
        )
        return existing_assignment

    if task.max_assignments_per_worker is not None:
        worker_assignments_result = await session.exec(
            select(func.count())
            .select_from(TaskAssignment)
            .where(
                TaskAssignment.task_id == task_id,
                TaskAssignment.worker_id == worker_id,
                TaskAssignment.status != TaskAssignmentStatus.EXPIRED,
                or_(
                    TaskAssignment.status != TaskAssignmentStatus.RESERVED,
                    TaskAssignment.expires_at > func.now(),
                ),
            )
        )
        if worker_assignments_result.one() >= task.max_assignments_per_worker:
            raise BadRequestException(
                "You have reached the execution limit for this task"
            )

    count_result = await session.exec(
        select(func.count())
        .select_from(TaskAssignment)
        .where(
            TaskAssignment.task_id == task_id,
            cast(Any, TaskAssignment.status).in_(TASK_SLOT_OCCUPYING_STATUSES),
            or_(
                TaskAssignment.status != TaskAssignmentStatus.RESERVED,
                TaskAssignment.expires_at > func.now(),
            ),
        )
    )
    active_count = count_result.one()

    if active_count >= task.required_assignments:
        logger.warning(
            "task_reservation_failed_no_slots",
            task_id=str(task_id),
            worker_id=str(worker_id),
            active_count=active_count,
            required_assignments=task.required_assignments,
        )
        raise TaskAlreadyReservedException()

    assignment = TaskAssignment(
        task_id=task_id,
        worker_id=worker_id,
        worker_history_id=(
            await session.exec(select(User.history_id).where(User.id == worker_id))
        ).one(),
        task_title=str(task.data_json.get("instruction") or "Task bez tytułu"),
        status=TaskAssignmentStatus.RESERVED,
        reserved_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc)
        + timedelta(minutes=task.time_limit_minutes),
    )

    session.add(assignment)
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "task_reserved",
        assignment_id=str(assignment.id),
        task_id=str(task_id),
        worker_id=str(worker_id),
        expires_at=assignment.expires_at.isoformat(),
    )

    return assignment
