from decimal import Decimal
from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import (
    TaskAssignmentNotFoundException,
    TaskNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.audit.models.AuditEntry import AuditEntry, DecisionType
from src.app.modules.audit.models.Dispute import Dispute, DisputeStatus
from src.app.modules.audit.services.quality_metric_service import (
    update_quality_metric_for_assignment,
)
from src.app.modules.campaigns.services.campaign_service import (
    release_assignment_reserve_if_campaign_stopped,
)
from src.app.modules.finance.services.transaction_service import pay_the_worker
from src.app.modules.finance.services.system_wallet import get_system_wallet
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task
from src.app.modules.tasks.services.task.task_assignment_service import change_status

logger = get_logger(__name__)

async def accept_task_assignment(
    session: AsyncSession,
    assignment_id: UUID,
) -> TaskAssignment:

    assignment = await change_status(
        session=session,
        assignment_id=assignment_id,
        old_status=TaskAssignmentStatus.SUBMITTED,
        new_status=TaskAssignmentStatus.ACCEPTED,
        commit=False,
    )

    await pay_worker_for_task_assignment(session, assignment_id, commit=False)
    await update_quality_metric_for_assignment(
        session,
        assignment,
        TaskAssignmentStatus.ACCEPTED,
    )
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "task_assignment_accepted",
        assignment_id=str(assignment.id),
        task_id=str(assignment.task_id),
        worker_id=str(assignment.worker_id),
    )

    return assignment

async def reject_task_assignment(
    session: AsyncSession,
    assignment_id: UUID,
    auditor_id: UUID,
    reason: str,
) -> TaskAssignment:

    assignment = await change_status(
        session=session,
        assignment_id=assignment_id,
        old_status=TaskAssignmentStatus.SUBMITTED,
        new_status=TaskAssignmentStatus.REJECTED_PENDING,
        commit=False,
    )
    session.add(
        AuditEntry(
            assignment_id=assignment.id,
            auditor_id=auditor_id,
            decision=DecisionType.REJECT,
            reason=reason,
        )
    )
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "task_assignment_rejection_pending",
        assignment_id=str(assignment.id),
        worker_id=str(assignment.worker_id),
    )

    return assignment

async def dispute_rejection(
    session: AsyncSession,
    assignment_id: UUID,
    worker_reason: str,
) -> TaskAssignment:

    assignment = await change_status(
        session=session,
        assignment_id=assignment_id,
        old_status=TaskAssignmentStatus.REJECTED_PENDING,
        new_status=TaskAssignmentStatus.DISPUTED
    )

    session.add(
        Dispute(
            assignment_id=assignment.id,
            worker_reason=worker_reason,
        )
    )
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "task_assignment_disputed",
        assignment_id=str(assignment.id),
        worker_id=str(assignment.worker_id),
        reason_length=len(worker_reason),
    )
    return assignment

async def auditor_won_dispute(
    session: AsyncSession,
    assignment_id: UUID,
) -> TaskAssignment:

    assignment = await change_status(
        session=session,
        assignment_id=assignment_id,
        old_status=TaskAssignmentStatus.DISPUTED,
        new_status=TaskAssignmentStatus.REJECTED,
        commit=False,
    )
    await release_assignment_reserve_if_campaign_stopped(
        session,
        assignment,
        TaskAssignmentStatus.DISPUTED,
    )

    await update_quality_metric_for_assignment(
        session,
        assignment,
        TaskAssignmentStatus.REJECTED,
    )
    result = await session.exec(
        select(Dispute).where(Dispute.assignment_id == assignment.id)
    )
    dispute = result.one_or_none()
    if dispute is not None:
        dispute.status = DisputeStatus.RESOLVED_REJECTED
        session.add(dispute)
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "auditor_won_task_assignment_dispute",
        assignment_id=str(assignment.id),
        worker_id=str(assignment.worker_id),
    )
    return assignment


async def worker_won_dispute(
    session: AsyncSession,
    assignment_id: UUID,
) -> TaskAssignment:

    assignment = await change_status(
        session=session,
        assignment_id=assignment_id,
        old_status=TaskAssignmentStatus.DISPUTED,
        new_status=TaskAssignmentStatus.ACCEPTED,
        commit=False,
    )

    await pay_worker_for_task_assignment(session, assignment_id, commit=False)
    await update_quality_metric_for_assignment(
        session,
        assignment,
        TaskAssignmentStatus.ACCEPTED,
    )
    result = await session.exec(
        select(Dispute).where(Dispute.assignment_id == assignment.id)
    )
    dispute = result.one_or_none()
    if dispute is not None:
        dispute.status = DisputeStatus.RESOLVED_ACCEPTED
        session.add(dispute)
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "worker_won_task_assignment_dispute",
        assignment_id=str(assignment.id),
        worker_id=str(assignment.worker_id),
    )

    return assignment

async def pay_worker_for_task_assignment(
    session: AsyncSession,
    assignment_id: UUID,
    commit: bool = True,
) -> TaskAssignment:

    amount = await session.exec(
        select(TaskAssignment).where(TaskAssignment.id == assignment_id)
    )
    assignment = amount.one_or_none()

    if not assignment:
        raise TaskAssignmentNotFoundException()

    if assignment.task_id is None or (
        assignment.worker_id is None and not assignment.platform_payout
    ):
        raise TaskNotFoundException()

    task = await session.exec(
        select(Task).where(Task.id == assignment.task_id)
    )
    task = task.one_or_none()

    if not task:
        raise TaskNotFoundException()
    
    amount = Decimal(task.reward)

    if amount > 0:
        if assignment.platform_payout:
            await get_system_wallet(session)
        worker_id = SYSTEM_USER_ID if assignment.platform_payout else assignment.worker_id
        if worker_id is None:
            raise TaskNotFoundException()
        await pay_the_worker(
            session,
            worker_id,
            task.campaign_id,
            amount,
            reference_id=assignment.id,
            commit=commit,
        )
    return assignment