from decimal import Decimal

from sqlmodel import select
from uuid import UUID
from src.app.core.exceptions import TaskAssignmentNotFoundException, TaskNotFoundException
from src.app.modules.tasks.services.task_assignment_service import change_status
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task
from src.app.modules.finance.services.transaction_service import pay_the_worker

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
    await session.commit()
    await session.refresh(assignment)

    return assignment

async def reject_task_assignment(
    session: AsyncSession,
    assignment_id: UUID,
) -> TaskAssignment:

    assignment = await change_status(
        session=session,
        assignment_id=assignment_id,
        old_status=TaskAssignmentStatus.SUBMITTED,
        new_status=TaskAssignmentStatus.REJECTED
    )

    return assignment

async def dispute_rejection(
    session: AsyncSession,
    assignment_id: UUID,
) -> TaskAssignment:

    assignment = await change_status(
        session=session,
        assignment_id=assignment_id,
        old_status=TaskAssignmentStatus.REJECTED,
        new_status=TaskAssignmentStatus.SUBMITTED
    )

    return assignment

async def auditor_won_dispute(
    session: AsyncSession,
    assignment_id: UUID,
) -> TaskAssignment:

    assignment = await change_status(
        session=session,
        assignment_id=assignment_id,
        old_status=TaskAssignmentStatus.SUBMITTED,
        new_status=TaskAssignmentStatus.REJECTED
    )

    return assignment


async def worker_won_dispute(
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
    await session.commit()
    await session.refresh(assignment)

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



    task = await session.exec(
        select(Task).where(Task.id == assignment.task_id)
    )
    task = task.one_or_none()

    if not task:
        raise TaskNotFoundException()
    
    amount = Decimal(task.reward)

    await pay_the_worker(
        session,
        assignment.worker_id,
        task.campaign_id,
        amount,
        reference_id=assignment.id,
        commit=commit,
    )
    return assignment