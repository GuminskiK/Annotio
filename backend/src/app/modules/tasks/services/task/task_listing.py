from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from sqlalchemy import asc, desc, or_
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.TaskAssignments import (
    TASK_SLOT_OCCUPYING_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
    TaskAnswerType,
    TaskContentType,
    TaskListItem,
    TaskPage,
)


async def list_tasks(
    session: AsyncSession,
    page: int = 1,
    page_size: int = 20,
    reward_min: Decimal | None = None,
    reward_max: Decimal | None = None,
    time_limit_min: int | None = None,
    time_limit_max: int | None = None,
    reward_order: str | None = None,
    time_order: str | None = None,
    content_type: TaskContentType | None = None,
    answer_type: TaskAnswerType | None = None,
    owner_id: UUID | None = None,
    campaign_id: UUID | None = None,
    available_only: bool = False,
    viewer_id: UUID | None = None,
    is_admin: bool = False,
) -> TaskPage:
    filters = []
    if reward_min is not None:
        filters.append(Task.reward >= reward_min)
    if reward_max is not None:
        filters.append(Task.reward <= reward_max)
    if time_limit_min is not None:
        filters.append(Task.time_limit_minutes >= time_limit_min)
    if time_limit_max is not None:
        filters.append(Task.time_limit_minutes <= time_limit_max)
    if content_type is not None:
        filters.append(Task.task_content_type == content_type)
    if answer_type is not None:
        filters.append(Task.task_answer_type == answer_type)
    if owner_id is not None:
        filters.append(Task.owner_id == owner_id)
    if campaign_id is not None:
        filters.append(Task.campaign_id == campaign_id)
    if not is_admin:
        if viewer_id is None:
            filters.extend(
                [
                    Campaign.status == CampaignStatus.ACTIVE,
                    Campaign.pause_requested_at.is_(None),
                    Task.active.is_(True),
                ]
            )
        else:
            filters.append(
                or_(
                    Campaign.requester_id == viewer_id,
                    (
                        (Campaign.status == CampaignStatus.ACTIVE)
                        & Campaign.pause_requested_at.is_(None)
                        & Task.active.is_(True)
                    ),
                )
            )
    if available_only:
        filters.extend(
            [
                Campaign.status == CampaignStatus.ACTIVE,
                Campaign.pause_requested_at.is_(None),
                Task.active.is_(True),
                (
                    select(func.count())
                    .select_from(TaskAssignment)
                    .where(
                        col(TaskAssignment.task_id) == col(Task.id),
                        cast(Any, TaskAssignment.status).in_(
                            TASK_SLOT_OCCUPYING_STATUSES
                        ),
                        or_(
                            cast(Any, TaskAssignment.status)
                            != TaskAssignmentStatus.RESERVED,
                            TaskAssignment.expires_at > func.now(),
                        ),
                    )
                    .correlate(Task)
                    .scalar_subquery()
                    < Task.required_assignments
                ),
            ]
        )
        if viewer_id is not None:
            filters.append(col(Task.owner_id) != viewer_id)
            worker_assignment_count = (
                select(func.count())
                .select_from(TaskAssignment)
                .where(
                    col(TaskAssignment.task_id) == col(Task.id),
                    col(TaskAssignment.worker_id) == viewer_id,
                    col(TaskAssignment.status) != TaskAssignmentStatus.EXPIRED,
                    or_(
                        col(TaskAssignment.status) != TaskAssignmentStatus.RESERVED,
                        col(TaskAssignment.expires_at) > func.now(),
                    ),
                )
                .correlate(Task)
                .scalar_subquery()
            )
            worker_reserved_count = (
                select(func.count())
                .select_from(TaskAssignment)
                .where(
                    col(TaskAssignment.task_id) == col(Task.id),
                    col(TaskAssignment.worker_id) == viewer_id,
                    col(TaskAssignment.status) == TaskAssignmentStatus.RESERVED,
                    col(TaskAssignment.expires_at) > func.now(),
                )
                .correlate(Task)
                .scalar_subquery()
            )
            filters.append(
                or_(
                    col(Task.max_assignments_per_worker).is_(None),
                    worker_assignment_count < col(Task.max_assignments_per_worker),
                )
            )
            filters.append(worker_reserved_count == 0)

    count_query = (
        select(func.count())
        .select_from(Task)
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
    )
    count_result = await session.exec(count_query.where(*filters))
    total = count_result.one()

    order_by = []
    if reward_order == "asc":
        order_by.append(asc(cast(Any, Task.reward)))
    elif reward_order == "desc":
        order_by.append(desc(cast(Any, Task.reward)))
    if time_order == "asc":
        order_by.append(asc(cast(Any, Task.time_limit_minutes)))
    elif time_order == "desc":
        order_by.append(desc(cast(Any, Task.time_limit_minutes)))
    if not order_by:
        order_by.append(Task.id)

    offset = (page - 1) * page_size
    result = await session.exec(
        select(Task, Campaign.title)
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(*filters)
        .order_by(*order_by)
        .offset(offset)
        .limit(page_size)
    )
    pages = (total + page_size - 1) // page_size if total else 0
    items = [
        TaskListItem(**task.model_dump(), campaign_title=campaign_title)
        for task, campaign_title in result.all()
    ]
    return TaskPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )
