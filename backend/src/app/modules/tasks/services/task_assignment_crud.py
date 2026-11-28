from uuid import UUID

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import TaskAssignmentNotFoundException
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment
from src.app.modules.tasks.models.TaskAssignments import (
    AssignmentHistoryRead,
    AssignmentStats,
    TaskAssignmentStatus,
)
from src.app.modules.audit.models.Dispute import Dispute
from src.app.core.logger import get_logger

logger = get_logger(__name__)


async def fetch_task_assignment_by_id(session: AsyncSession, task_assignment_id: UUID):

    result = await session.exec(select(TaskAssignment).where(TaskAssignment.id == task_assignment_id))
    task_assignment = result.one_or_none()

    if not task_assignment:
        logger.warning("task_assignment_fetch_failed", assignment_id=str(task_assignment_id))
        raise TaskAssignmentNotFoundException()

    return task_assignment


async def fetch_user_task_assignments(session: AsyncSession, worker_id: UUID):

    result = await session.exec(select(TaskAssignment).where(TaskAssignment.worker_id == worker_id))
    return result.all()


async def fetch_my_assignment_history(
    session: AsyncSession,
    worker_id: UUID,
) -> list[AssignmentHistoryRead]:
    result = await session.exec(
        select(TaskAssignment, Dispute)
        .outerjoin(
            Dispute,
            col(Dispute.assignment_id) == col(TaskAssignment.id),
        )
        .where(TaskAssignment.worker_id == worker_id)
        .order_by(col(TaskAssignment.reserved_at).desc())
    )
    return [
        AssignmentHistoryRead(
            id=assignment.id,
            task_id=assignment.task_id,
            status=assignment.status,
            expires_at=assignment.expires_at,
            reserved_at=assignment.reserved_at,
            submitted_at=assignment.submitted_at,
            rejected_at=assignment.rejected_at,
            dispute_id=dispute.id if dispute else None,
            dispute_status=dispute.status.value if dispute else None,
            dispute_reason=dispute.worker_reason if dispute else None,
        )
        for assignment, dispute in result.all()
    ]


async def fetch_my_assignment_stats(
    session: AsyncSession,
    worker_id: UUID,
) -> AssignmentStats:
    assignments = await fetch_user_task_assignments(session, worker_id)
    active_statuses = {
        TaskAssignmentStatus.RESERVED,
        TaskAssignmentStatus.SUBMITTED,
        TaskAssignmentStatus.REJECTED_PENDING,
        TaskAssignmentStatus.DISPUTED,
    }
    return AssignmentStats(
        total=len(assignments),
        active=sum(assignment.status in active_statuses for assignment in assignments),
        completed=sum(assignment.status == TaskAssignmentStatus.ACCEPTED for assignment in assignments),
        disputed=sum(assignment.status == TaskAssignmentStatus.DISPUTED for assignment in assignments),
        rejected=sum(assignment.status == TaskAssignmentStatus.REJECTED for assignment in assignments),
        expired=sum(assignment.status == TaskAssignmentStatus.EXPIRED for assignment in assignments),
    )