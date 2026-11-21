from uuid import UUID

from typing import Any, cast

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import CampaignNotFoundException, TaskNotFoundException
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment, TaskAssignmentStatus
from src.app.modules.tasks.models.Tasks import Task


async def fetch_task_result(session: AsyncSession, task_id: UUID, user_id: UUID) -> dict:
    task_result = await session.exec(
        select(Task).where(Task.id == task_id, Task.owner_id == user_id)
    )
    if task_result.one_or_none() is None:
        raise TaskNotFoundException()

    result = await session.exec(
        select(TaskAssignment.result_data_json)
        .where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
            cast(Any, TaskAssignment.result_data_json).is_not(None),
        )
    )

    return {
        "task_id": task_id,
        "results": list(result.all()),
    }


async def fetch_campaign_result(session: AsyncSession, campaign_id: UUID, user_id: UUID) -> dict:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.client_id == user_id,
        )
    )
    if campaign_result.one_or_none() is None:
        raise CampaignNotFoundException()

    result = await session.exec(
        select(Task.id, TaskAssignment.result_data_json)
        .join(
            TaskAssignment,
            cast(Any, TaskAssignment.task_id) == cast(Any, Task.id),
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

    return {
        "campaign_id": campaign_id,
        "results": [
            {"task_id": task_id, "results": results}
            for task_id, results in grouped.items()
        ],
    }
