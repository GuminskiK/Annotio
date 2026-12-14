import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, inspect, or_
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.deps.dbs import db_deps
from src.app.modules.audit.services.quality_metric_service import (
    block_users_if_rejection_rate_too_high,
    update_quality_metric_for_assignment,
)
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.campaigns.services.campaign_service import (
    advance_campaign_lifecycle,
    release_assignment_reserve_if_campaign_stopped,
)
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
        assignment.draft_data_json = None
        assignment.draft_updated_at = None
        session.add(assignment)
        await release_assignment_reserve_if_campaign_stopped(
            session,
            assignment,
            TaskAssignmentStatus.RESERVED,
        )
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
        await release_assignment_reserve_if_campaign_stopped(
            session,
            assignment,
            TaskAssignmentStatus.REJECTED_PENDING,
        )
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
    campaign_table = inspect(Campaign).local_table
    task_table = inspect(Task).local_table
    assignment_table = inspect(TaskAssignment).local_table
    campaign_columns = campaign_table.c
    task_columns = task_table.c
    assignment_columns = assignment_table.c
    delays_result = await session.exec(
        select(campaign_columns.auto_accept_delay_hours)
        .join(task_table, task_columns.campaign_id == campaign_columns.id)
        .join(assignment_table, assignment_columns.task_id == task_columns.id)
        .where(assignment_columns.status == TaskAssignmentStatus.SUBMITTED)
        .distinct()
    )
    for delay_hours in delays_result.all():
        deadline = now - timedelta(hours=delay_hours)
        candidates_result = await session.exec(
            select(TaskAssignment, Task, Campaign)
            .join(task_table, task_columns.id == assignment_columns.task_id)
            .join(campaign_table, campaign_columns.id == task_columns.campaign_id)
            .where(
                assignment_columns.status == TaskAssignmentStatus.SUBMITTED,
                campaign_columns.auto_accept_delay_hours == delay_hours,
                or_(
                    assignment_columns.submitted_at <= deadline,
                    and_(
                        assignment_columns.submitted_at.is_(None),
                        assignment_columns.reserved_at <= deadline,
                    ),
                ),
            )
        )
        for candidate, task, campaign in candidates_result.all():
            assignment_result = await session.exec(
                select(TaskAssignment)
                .where(
                    TaskAssignment.id == candidate.id,
                    TaskAssignment.status == TaskAssignmentStatus.SUBMITTED,
                )
                .with_for_update()
            )
            assignment = assignment_result.one_or_none()
            if assignment is None:
                continue

            delay_result = await session.exec(
                select(Campaign.auto_accept_delay_hours).where(
                    Campaign.id == campaign.id
                )
            )
            current_delay = delay_result.one()
            submitted_at = assignment.submitted_at or assignment.reserved_at
            if submitted_at > now - timedelta(hours=current_delay):
                continue

            assignment.status = TaskAssignmentStatus.ACCEPTED
            session.add(assignment)
            await update_quality_metric_for_assignment(
                session,
                assignment,
                TaskAssignmentStatus.ACCEPTED,
            )

            if task.reward > 0:
                if assignment.worker_id is None:
                    raise ValueError(
                        f"Submitted assignment {assignment.id} has no worker"
                    )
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
        await advance_campaign_lifecycle(session, now)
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
