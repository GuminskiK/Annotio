from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.datetime_utils import as_utc
from src.app.core.exceptions import (
    TaskAssignmentNotFoundException,
    TaskNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.modules.tasks.models.AssignmentResponseFile import (
    AssignmentResponseFile,
    AssignmentResponseFileRead,
)
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
)
from src.app.modules.tasks.models.TaskViews import TaskAssignmentView, TaskResourceView

from src.app.modules.tasks.services.task.assignment_answer_validation import (
    _validate_assignment_answer,
)
from src.app.modules.tasks.services.task.assignment_reservation import (
    reserve_task as reserve_task,
)

logger = get_logger(__name__)


async def _fetch_active_worker_assignment(
    session: AsyncSession,
    assignment_id: UUID,
    user_id: UUID,
) -> TaskAssignment:
    result = await session.exec(
        select(TaskAssignment)
        .where(
            TaskAssignment.id == assignment_id,
            TaskAssignment.worker_id == user_id,
        )
        .with_for_update()
    )
    assignment = result.one_or_none()
    if (
        assignment is None
        or assignment.status != TaskAssignmentStatus.RESERVED
        or as_utc(assignment.expires_at) <= datetime.now(timezone.utc)
    ):
        raise TaskAssignmentNotFoundException()
    return assignment


async def save_task_assignment_draft(
    session: AsyncSession,
    assignment_id: UUID,
    user_id: UUID,
    draft_data_json: dict[str, Any],
) -> TaskAssignment:
    assignment = await _fetch_active_worker_assignment(
        session,
        assignment_id,
        user_id,
    )
    assignment.draft_data_json = draft_data_json
    assignment.draft_updated_at = datetime.now(timezone.utc)
    session.add(assignment)
    await session.commit()
    await session.refresh(assignment)
    return assignment


async def submit_task_assignment(
    session: AsyncSession, assignment_id: UUID, user_id: UUID, result_data_json: dict
) -> TaskAssignment:
    assignment = await _fetch_active_worker_assignment(
        session,
        assignment_id,
        user_id,
    )

    task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
    task = task_result.one_or_none()
    if task is None:
        raise TaskNotFoundException()
    await _validate_assignment_answer(session, assignment, task, result_data_json)

    assignment.status = TaskAssignmentStatus.SUBMITTED
    assignment.result_data_json = result_data_json
    assignment.draft_data_json = None
    assignment.draft_updated_at = None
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
        logger.warning(
            "task_assignment_status_failed_not_found", assignment_id=str(assignment_id)
        )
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

    response_files_result = await session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.assignment_id == assignment.id
        )
    )
    response_files = list(response_files_result.all())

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
                question_key=resource.question_key,
                original_name=resource.original_name,
                content_type=resource.content_type,
                url=f"/api/task_assignments/{assignment.id}/files/{resource.id}",
            )
            for resource in resources
        ],
        draft_data_json=(
            assignment.draft_data_json
            if user_id is not None and assignment.worker_id == user_id
            else None
        ),
        draft_updated_at=(
            assignment.draft_updated_at
            if user_id is not None and assignment.worker_id == user_id
            else None
        ),
        result_data_json=assignment.result_data_json,
        result_files=[
            AssignmentResponseFileRead(
                id=response_file.id,
                question_key=response_file.question_key,
                original_name=response_file.original_name,
                content_type=response_file.content_type,
                size_bytes=response_file.size_bytes,
                url=f"/api/task_assignments/{assignment.id}/response-files/{response_file.id}",
            )
            for response_file in response_files
        ],
    )
