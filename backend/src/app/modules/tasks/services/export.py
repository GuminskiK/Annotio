from typing import Any, cast
from uuid import UUID

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    CampaignNotFoundException,
    ConflictException,
    TaskNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task

logger = get_logger(__name__)


def _result_file_data(file: AssignmentResponseFile) -> dict[str, Any]:
    return {
        "id": file.id,
        "assignment_id": file.assignment_id,
        "question_key": file.question_key,
        "original_name": file.original_name,
        "content_type": file.content_type,
        "size_bytes": file.size_bytes,
        "url": f"/api/task_assignments/{file.assignment_id}/response-files/{file.id}",
    }


async def fetch_task_result(session: AsyncSession, task_id: UUID, user_id: UUID) -> dict:
    task_result = await session.exec(
        select(Task).where(Task.id == task_id, Task.owner_id == user_id)
    )
    task = task_result.one_or_none()
    if task is None:
        logger.warning("task_result_export_failed_not_found", task_id=str(task_id), user_id=str(user_id))
        raise TaskNotFoundException()

    accepted_count_result = await session.exec(
        select(func.count(col(TaskAssignment.id))).where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
        )
    )
    if accepted_count_result.one() < task.required_assignments:
        raise ConflictException(
            "Task results are available only after all required assignments are accepted"
        )

    result = await session.exec(
        select(TaskAssignment.result_data_json)
        .where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
            cast(Any, TaskAssignment.result_data_json).is_not(None),
        )
    )

    files_result = await session.exec(
        select(AssignmentResponseFile)
        .join(TaskAssignment, col(AssignmentResponseFile.assignment_id) == col(TaskAssignment.id))
        .where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
            cast(Any, TaskAssignment.result_data_json).is_not(None),
        )
    )
    payload = {
        "task_id": task_id,
        "results": list(result.all()),
        "files": [_result_file_data(file) for file in files_result.all()],
    }
    logger.info(
        "task_result_exported",
        task_id=str(task_id),
        user_id=str(user_id),
        result_count=len(payload["results"]),
    )
    return payload


async def fetch_campaign_result(session: AsyncSession, campaign_id: UUID, user_id: UUID) -> dict:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.requester_id == user_id,
        )
    )
    if campaign_result.one_or_none() is None:
        logger.warning("campaign_result_export_failed_not_found", campaign_id=str(campaign_id), user_id=str(user_id))
        raise CampaignNotFoundException()

    completed_task_ids = (
        select(cast(Any, TaskAssignment.task_id).label("task_id"))
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(TaskAssignment.status == TaskAssignmentStatus.ACCEPTED)
        .group_by(
            cast(Any, TaskAssignment.task_id),
            cast(Any, Task.required_assignments),
        )
        .having(
            func.count(col(TaskAssignment.id))
            >= cast(Any, Task.required_assignments)
        )
        .subquery()
    )
    result = await session.exec(
        select(Task.id, TaskAssignment.result_data_json)
        .join(
            TaskAssignment,
            cast(Any, TaskAssignment.task_id) == cast(Any, Task.id),
        )
        .join(
            completed_task_ids,
            completed_task_ids.c.task_id == Task.id,
        )
        .where(
            Task.campaign_id == campaign_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
            cast(Any, TaskAssignment.result_data_json).is_not(None),
        )
    )

    grouped: dict[UUID, list[dict[str, Any]]] = {}
    for task_id, result_data in result.all():
        if result_data is not None:
            grouped.setdefault(task_id, []).append(cast(dict[str, Any], result_data))

    files_result = await session.exec(
        select(TaskAssignment.task_id, AssignmentResponseFile)
        .join(AssignmentResponseFile, col(AssignmentResponseFile.assignment_id) == col(TaskAssignment.id))
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .join(completed_task_ids, completed_task_ids.c.task_id == Task.id)
        .where(
            Task.campaign_id == campaign_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
            cast(Any, TaskAssignment.result_data_json).is_not(None),
        )
    )
    files_by_task: dict[UUID, list[dict[str, Any]]] = {}
    for task_id, file in files_result.all():
        if task_id is not None:
            files_by_task.setdefault(task_id, []).append(_result_file_data(file))

    payload = {
        "campaign_id": campaign_id,
        "results": [
            {"task_id": task_id, "results": results, "files": files_by_task.get(task_id, [])}
            for task_id, results in grouped.items()
        ],
    }
    logger.info(
        "campaign_result_exported",
        campaign_id=str(campaign_id),
        user_id=str(user_id),
        task_result_count=len(payload["results"]),
    )
    return payload
