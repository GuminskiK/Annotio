from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID

from sqlalchemy import desc, or_
from sqlmodel import func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    TaskAlreadyReservedException,
    TaskAssignmentNotFoundException,
    TaskNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TASK_SLOT_OCCUPYING_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task
from src.app.modules.tasks.models.TaskViews import TaskAssignmentView, TaskResourceView

logger = get_logger(__name__)

async def reserve_task(
    session: AsyncSession,
    task_id: UUID,
    worker_id: UUID,
) -> TaskAssignment:
    
    task_result = await session.exec(
        select(Task)
        .where(Task.id == task_id)
        .with_for_update()
    )

    task = task_result.one_or_none()

    if task is None:
        logger.warning("task_reservation_failed_task_not_found", task_id=str(task_id), worker_id=str(worker_id))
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
        task_title=str(task.data_json.get("instruction") or "Task bez tytułu"),
        status=TaskAssignmentStatus.RESERVED,
        reserved_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=task.time_limit_minutes),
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

async def fetch_task_assignment_by_token(
    session: AsyncSession,
    token: str,
    user_id: UUID
) -> TaskAssignment:
    result = await session.exec(
        select(TaskAssignment)
        .where(
            TaskAssignment.token == token,
            TaskAssignment.worker_id == user_id,
            TaskAssignment.expires_at > func.now()
        )
    )
    assignment = result.one_or_none()
    if assignment is None:
        logger.warning("task_assignment_fetch_failed_token", user_id=str(user_id))
        raise TaskAssignmentNotFoundException()
    return assignment

async def submit_task_assignment(
    session: AsyncSession,
    token: str,
    user_id: UUID,
    result_data_json: dict
) -> TaskAssignment:
    assignment = await fetch_task_assignment_by_token(session, token, user_id)

    if assignment.status != TaskAssignmentStatus.RESERVED:
        logger.warning(
            "task_assignment_submit_invalid_status",
            assignment_id=str(assignment.id),
            worker_id=str(user_id),
            status=assignment.status.value,
        )
        raise TaskNotFoundException()

    assignment.status = TaskAssignmentStatus.SUBMITTED
    assignment.result_data_json = result_data_json
    assignment.submitted_at = datetime.now(timezone.utc)

    session.add(assignment)
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "task_assignment_submitted",
        assignment_id=str(assignment.id),
        task_id=str(assignment.task_id),
        worker_id=str(user_id),
    )

    return assignment

async def change_status(
    session: AsyncSession,
    assignment_id: UUID,
    old_status: TaskAssignmentStatus,
    new_status: TaskAssignmentStatus,
    commit: bool = True,
) -> TaskAssignment:
    result = await session.exec(
        select(TaskAssignment)
        .where(TaskAssignment.id == assignment_id)
        .with_for_update()
    )
    assignment = result.one_or_none()

    if assignment is None:
        logger.warning("task_assignment_status_failed_not_found", assignment_id=str(assignment_id))
        raise TaskAssignmentNotFoundException()

    if assignment.status != old_status:
        logger.warning(
            "task_assignment_status_transition_invalid",
            assignment_id=str(assignment_id),
            old_status=old_status.value,
            actual_status=assignment.status.value,
            new_status=new_status.value,
        )
        raise TaskNotFoundException()

    assignment.status = new_status
    if new_status == TaskAssignmentStatus.SUBMITTED:
        assignment.submitted_at = datetime.now(timezone.utc)
    elif new_status == TaskAssignmentStatus.REJECTED_PENDING:
        assignment.rejected_at = datetime.now(timezone.utc)
    elif new_status == TaskAssignmentStatus.REJECTED:
        assignment.rejected_at = assignment.rejected_at or datetime.now(timezone.utc)

    session.add(assignment)
    if commit:
        await session.commit()
        await session.refresh(assignment)
    logger.info(
        "task_assignment_status_changed",
        assignment_id=str(assignment.id),
        task_id=str(assignment.task_id),
        worker_id=str(assignment.worker_id),
        old_status=old_status.value,
        new_status=new_status.value,
    )

    return assignment


async def fetch_task_assignment_view(
    session: AsyncSession,
    assignment_id: UUID,
    user_id: UUID | None,
    resource_id: UUID | None = None,
):
    conditions = [TaskAssignment.id == assignment_id]
    if user_id is not None:
        conditions.append(TaskAssignment.worker_id == user_id)
    assignment_result = await session.exec(select(TaskAssignment).where(*conditions))
    assignment = assignment_result.one_or_none()
    if assignment is None:
        raise TaskAssignmentNotFoundException()

    task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
    task = task_result.one_or_none()
    if task is None:
        raise TaskNotFoundException()

    resources_result = await session.exec(
        select(ResourceFile).where(ResourceFile.task_id == task.id)
    )
    resources = list(resources_result.all())
    if resource_id is not None:
        resource = next((item for item in resources if item.id == resource_id), None)
        return resource.storage_path if resource else None

    return TaskAssignmentView(
        assignment_id=assignment.id,
        task_id=task.id,
        status=assignment.status,
        expires_at=assignment.expires_at,
        task_content_type=task.task_content_type,
        task_answer_type=task.task_answer_type,
        data_json=task.data_json,
        resource_files=[
            TaskResourceView(
                id=resource.id,
                original_name=resource.original_name,
                url=f"/api/task_assignments/{assignment.id}/files/{resource.id}",
            )
            for resource in resources
        ],
        result_data_json=assignment.result_data_json,
    )