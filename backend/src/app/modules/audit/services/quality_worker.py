import asyncio
from datetime import datetime, timedelta, timezone

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.deps.dbs import db_deps
from src.app.modules.campaigns.services.campaign_service import (
    advance_requested_campaign_pauses,
)
from src.app.modules.audit.services.quality_metric_service import (
    block_users_if_rejection_rate_too_high,
    update_quality_metric_for_assignment,
)
from src.app.modules.campaigns.models.Campaigns import AcceptanceStrategy, Campaign
from src.app.modules.finance.services.transaction_service import pay_the_worker
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task

logger = get_logger(__name__)


async def expire_reserved_assignments(session: AsyncSession, now: datetime) -> None:
    result = await session.exec(
        select(TaskAssignment).where(
            TaskAssignment.status == TaskAssignmentStatus.RESERVED,
            TaskAssignment.expires_at <= now,
        ).with_for_update()
    )
    for assignment in result.all():
        assignment.status = TaskAssignmentStatus.EXPIRED
        session.add(assignment)
        await update_quality_metric_for_assignment(
            session,
            assignment,
            TaskAssignmentStatus.EXPIRED,
        )
        logger.info(
            "quality_worker_assignment_expired",
            assignment_id=str(assignment.id),
            worker_id=str(assignment.worker_id),
            task_id=str(assignment.task_id),
        )
    await session.commit()


async def finalize_rejected_assignments(session: AsyncSession, now: datetime) -> None:
    appeal_deadline = now - timedelta(hours=settings.REJECTION_APPEAL_HOURS)
    result = await session.exec(
        select(TaskAssignment).where(
            TaskAssignment.status == TaskAssignmentStatus.REJECTED_PENDING,
            TaskAssignment.rejected_at <= appeal_deadline,
        ).with_for_update()
    )
    for assignment in result.all():
        assignment.status = TaskAssignmentStatus.REJECTED
        session.add(assignment)
        await update_quality_metric_for_assignment(
            session,
            assignment,
            TaskAssignmentStatus.REJECTED,
        )
        logger.info(
            "quality_worker_rejection_finalized",
            assignment_id=str(assignment.id),
            worker_id=str(assignment.worker_id),
            task_id=str(assignment.task_id),
        )
    await session.commit()


async def auto_accept_submissions(session: AsyncSession, now: datetime) -> None:
    deadline = now - timedelta(hours=settings.AUTO_ACCEPT_DELAY_HOURS)
    result = await session.exec(
        select(TaskAssignment)
        .join(Task, Task.id == TaskAssignment.task_id)
        .join(Campaign, Campaign.id == Task.campaign_id)
        .where(
            TaskAssignment.status == TaskAssignmentStatus.SUBMITTED,
            TaskAssignment.submitted_at <= deadline,
            Campaign.acceptance_strategy == AcceptanceStrategy.AUTO_ACCEPT,
        ).with_for_update()
    )
    for assignment in result.all():
        assignment.status = TaskAssignmentStatus.ACCEPTED
        session.add(assignment)
        await update_quality_metric_for_assignment(
            session,
            assignment,
            TaskAssignmentStatus.ACCEPTED,
        )

        task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
        task = task_result.one_or_none()
        if task is not None:
            await pay_the_worker(
                session,
                assignment.worker_id,
                task.campaign_id,
                task.reward,
                reference_id=assignment.id,
                commit=False,
            )
            logger.info(
                "quality_worker_assignment_auto_accepted",
                assignment_id=str(assignment.id),
                worker_id=str(assignment.worker_id),
                task_id=str(assignment.task_id),
            )
    await session.commit()


async def run_quality_worker_once() -> None:
    now = datetime.now(timezone.utc)
    async with db_deps.AsyncSessionLocal() as session:
        await expire_reserved_assignments(session, now)
        await finalize_rejected_assignments(session, now)
        await auto_accept_submissions(session, now)
        await advance_requested_campaign_pauses(session, now)
        await block_users_if_rejection_rate_too_high(session, db_deps.get_redis())


async def quality_worker() -> None:
    while True:
        try:
            await run_quality_worker_once()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.exception("quality_worker_run_failed", error=str(error))
        await asyncio.sleep(settings.QUALITY_WORKER_INTERVAL_SECONDS)
