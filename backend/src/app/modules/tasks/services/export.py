from uuid import UUID

from typing import Any, cast

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import CampaignNotFoundException, TaskNotFoundException
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment, TaskAssignmentStatus
from src.app.modules.tasks.models.Tasks import Task
from src.app.core.logger import get_logger

logger = get_logger(__name__)


async def fetch_task_result(session: AsyncSession, task_id: UUID, user_id: UUID) -> dict:
    task_result = await session.exec(
        select(Task).where(Task.id == task_id, Task.owner_id == user_id)
    )
    if task_result.one_or_none() is None:
        logger.warning("task_result_export_failed_not_found", task_id=str(task_id), user_id=str(user_id))
        raise TaskNotFoundException()

    result = await session.exec(
        select(TaskAssignment.result_data_json)
        .where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
            cast(Any, TaskAssignment.result_data_json).is_not(None),
        )
    )

    payload = {
        "task_id": task_id,
        "results": list(result.all()),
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
            Campaign.client_id == user_id,
        )
    )
    if campaign_result.one_or_none() is None:
        logger.warning("campaign_result_export_failed_not_found", campaign_id=str(campaign_id), user_id=str(user_id))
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

    payload = {
        "campaign_id": campaign_id,
        "results": [
            {"task_id": task_id, "results": results}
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
