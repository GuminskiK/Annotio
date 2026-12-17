from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from sqlalchemy.orm import selectinload
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.exceptions import (
    BadRequestException,
    CampaignNotDraft,
    CampaignNotFoundException,
    ConflictException,
    UserNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.campaigns.models.CampaignAuditor import (
    CampaignAuditor,
    CampaignAuditorRead,
)
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignAcceptancePolicyConfig,
    CampaignCreate,
    CampaignRead,
    CampaignStatus,
    CampaignUpdate,
    WorkerCampaignView,
)
from src.app.modules.finance.services.transaction_service import (
    lock_funds,
    release_funds,
)
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskContentType
from src.app.modules.tasks.services.stats import fetch_public_campaign_stats

logger = get_logger(__name__)


async def _campaign_read(
    session: AsyncSession,
    campaign: Campaign,
) -> CampaignRead:
    response = CampaignRead.model_validate(campaign)
    if campaign.status not in {CampaignStatus.PAUSED, CampaignStatus.ENDING}:
        return response

    pending_result = await session.exec(
        select(func.count())
        .select_from(TaskAssignment)
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            Task.campaign_id == campaign.id,
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
    )
    pending_count = pending_result.one()
    estimate = None
    if pending_count:
        reserved_result = await session.exec(
            select(func.count())
            .select_from(TaskAssignment)
            .join(Task, col(Task.id) == col(TaskAssignment.task_id))
            .where(
                Task.campaign_id == campaign.id,
                TaskAssignment.status == TaskAssignmentStatus.RESERVED,
            )
        )
        if reserved_result.one() == pending_count:
            estimate_result = await session.exec(
                select(func.max(TaskAssignment.expires_at))
                .select_from(TaskAssignment)
                .join(Task, col(Task.id) == col(TaskAssignment.task_id))
                .where(
                    Task.campaign_id == campaign.id,
                    TaskAssignment.status == TaskAssignmentStatus.RESERVED,
                )
            )
            estimate = estimate_result.one()

    return response.model_copy(
        update={
            "pause_pending_assignments": pending_count,
            "pause_estimated_at": estimate,
            "ending_pending_assignments": (
                pending_count if campaign.status == CampaignStatus.ENDING else 0
            ),
        }
    )


async def _campaign_open_assignment_budget(
    session: AsyncSession,
    campaign_id: UUID,
) -> Decimal:
    result = await session.exec(
        select(Task.reward, func.count(TaskAssignment.id))
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            Task.campaign_id == campaign_id,
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
        .group_by(Task.id, Task.reward)
    )
    return sum(
        (Decimal(reward) * assignment_count for reward, assignment_count in result.all()),
        start=Decimal(0),
    )


async def _release_campaign_budget_to(
    session: AsyncSession,
    campaign: Campaign,
    retained_amount: Decimal,
    description: str,
) -> None:
    locked_budget = Decimal(campaign.locked_budget)
    if retained_amount > locked_budget:
        raise BadRequestException(
            "Campaign funds are insufficient to cover open assignments"
        )
    amount_to_release = locked_budget - retained_amount
    if amount_to_release > 0:
        await release_funds(
            session,
            campaign.requester_id,
            amount_to_release,
            description=description,
            commit=False,
        )
    campaign.locked_budget = retained_amount
    session.add(campaign)


async def _validate_campaign_tasks_ready(
    session: AsyncSession,
    campaign_id: UUID,
) -> list[Task]:
    task_result = await session.exec(
        select(Task).where(Task.campaign_id == campaign_id)
    )
    tasks = list(task_result.all())
    active_tasks = [task for task in tasks if task.active]
    if not active_tasks:
        raise BadRequestException(
            "A campaign needs at least one active task before publishing"
        )

    for task in active_tasks:
        if task.task_content_type in {
            TaskContentType.IMAGE,
            TaskContentType.VIDEO,
            TaskContentType.AUDIO,
        }:
            resource_result = await session.exec(
                select(func.count())
                .select_from(ResourceFile)
                .where(ResourceFile.task_id == task.id)
            )
            if resource_result.one() == 0:
                raise BadRequestException(
                    f"Task {task.id} needs at least one uploaded media file"
                )

    pending_upload_result = await session.exec(
        select(func.count())
        .select_from(FileUploadSession)
        .join(Task, col(Task.id) == col(FileUploadSession.task_id))
        .where(
            Task.campaign_id == campaign_id,
            FileUploadSession.purpose == "task_resource",
            FileUploadSession.status == "pending",
        )
    )
    if pending_upload_result.one():
        raise ConflictException(
            "A campaign cannot be published while task files are uploading"
        )
    return active_tasks


async def release_assignment_reserve_if_campaign_stopped(
    session: AsyncSession,
    assignment: TaskAssignment,
    previous_status: TaskAssignmentStatus,
) -> None:
    if (
        previous_status not in OPEN_ASSIGNMENT_STATUSES
        or assignment.status not in {
            TaskAssignmentStatus.REJECTED,
            TaskAssignmentStatus.EXPIRED,
        }
        or assignment.task_id is None
    ):
        return

    result = await session.exec(
        select(Task, Campaign)
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(Task.id == assignment.task_id)
        .with_for_update()
    )
    row = result.one_or_none()
    if row is None:
        return
    task, campaign = row
    if campaign.status not in {CampaignStatus.PAUSED, CampaignStatus.ENDING}:
        return

    reward = Decimal(task.reward)
    if reward > Decimal(campaign.locked_budget):
        raise BadRequestException(
            "Campaign funds are insufficient to settle the expired assignment"
        )
    await release_funds(
        session,
        campaign.requester_id,
        reward,
        description=f"Release funds for closed assignment {assignment.id}",
        commit=False,
    )
    campaign.locked_budget = Decimal(campaign.locked_budget) - reward
    session.add(campaign)


async def advance_campaign_lifecycle(
    session: AsyncSession,
    now: datetime,
) -> int:
    result = await session.exec(
        select(Campaign)
        .where(
            Campaign.status.in_(
                {CampaignStatus.ACTIVE, CampaignStatus.ENDING, CampaignStatus.PAUSED}
            ),
        )
        .with_for_update()
    )
    finished_count = 0
    for campaign in result.all():
        if campaign.status == CampaignStatus.PAUSED and campaign.requester_id != SYSTEM_USER_ID:
            continue
        tasks_result = await session.exec(
            select(Task).where(Task.campaign_id == campaign.id)
        )
        tasks = list(tasks_result.all())
        if not tasks and campaign.requester_id != SYSTEM_USER_ID:
            continue

        task_ids = [task.id for task in tasks]
        assignments_result = await session.exec(
            select(TaskAssignment).where(TaskAssignment.task_id.in_(task_ids))
        )
        assignments = list(assignments_result.all())
        open_assignments = [
            assignment
            for assignment in assignments
            if assignment.status in OPEN_ASSIGNMENT_STATUSES
        ]
        if open_assignments:
            continue

        if campaign.status == CampaignStatus.ACTIVE:
            accepted_counts: dict[UUID, int] = {}
            for assignment in assignments:
                if assignment.status == TaskAssignmentStatus.ACCEPTED:
                    accepted_counts[assignment.task_id] = (
                        accepted_counts.get(assignment.task_id, 0) + 1
                    )
            if any(
                task.active
                and accepted_counts.get(task.id, 0) < task.required_assignments
                for task in tasks
            ):
                continue

        await _release_campaign_budget_to(
            session,
            campaign,
            Decimal(0),
            f"Release remaining funds for finished campaign {campaign.id}",
        )
        campaign.status = CampaignStatus.FINISHED
        campaign.completed_at = now
        session.add(campaign)
        finished_count += 1

    if finished_count:
        await session.commit()
    return finished_count


async def create_campaign(session: AsyncSession, campaign: CampaignCreate, user_id: UUID):
    
    data = campaign.model_dump(exclude={"requester_id"})
    db_campaign = Campaign(**data, requester_id=user_id)
    session.add(db_campaign)
    await session.commit()
    await session.refresh(db_campaign)
    logger.info("campaign_created", campaign_id=str(db_campaign.id), requester_id=str(user_id))

    return await _campaign_read(session, db_campaign)


async def fetch_campaign_by_id(
    session: AsyncSession,
    campaign_id: UUID,
    user_id: UUID,
    is_admin: bool = False,
):

    result = await session.exec(select(Campaign).where(Campaign.id == campaign_id))
    campaign = result.one_or_none()

    if not campaign or (campaign.requester_id != user_id and not is_admin):
        raise CampaignNotFoundException()

    return await _campaign_read(session, campaign)


async def fetch_worker_campaign_view(
    session: AsyncSession,
    campaign_id: UUID,
) -> WorkerCampaignView:
    result = await session.exec(
        select(Campaign)
        .options(
            selectinload(cast(Any, Campaign.requester)).selectinload(
                cast(Any, User.quality_metric)
            )
        )
        .where(
            Campaign.id == campaign_id,
            Campaign.status == CampaignStatus.ACTIVE,
            Campaign.pause_requested_at.is_(None),
        )
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()

    creator = campaign.requester
    ranking = creator.quality_metric
    creator_rank = (
        ranking.rejection_rate
        if ranking is not None
        and ranking.total_tasks >= settings.MIN_RANKING_TASK_NUMBER
        and not ranking.blocked
        else None
    )
    stats = await fetch_public_campaign_stats(session, campaign_id)
    return WorkerCampaignView(
        campaign_id=campaign.id,
        title=campaign.title,
        description=campaign.description,
        creator_username=creator.username,
        creator_rejection_rate=creator_rank,
        stats=stats,
    )


async def fetch_user_campaigns(session: AsyncSession, requester_id: UUID):

    result = await session.exec(select(Campaign).where(Campaign.requester_id == requester_id))
    return [
        await _campaign_read(session, campaign)
        for campaign in result.all()
    ]


async def fetch_campaign_auditors(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
) -> list[CampaignAuditorRead]:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
    )
    if campaign_result.one_or_none() is None:
        raise CampaignNotFoundException()

    result = await session.exec(
        select(CampaignAuditor.auditor_id, User.username)
        .join(User, col(User.id) == col(CampaignAuditor.auditor_id))
        .where(CampaignAuditor.campaign_id == campaign_id)
        .order_by(User.username)
    )
    return [
        CampaignAuditorRead(auditor_id=auditor_id, username=username)
        for auditor_id, username in result.all()
    ]


async def add_campaign_auditor(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
    username: str,
) -> CampaignAuditorRead:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
    )
    campaign = campaign_result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    user_result = await session.exec(select(User).where(User.username == username))
    auditor = user_result.one_or_none()
    if auditor is None:
        raise UserNotFoundException()
    if Role.AUDITOR not in auditor.roles:
        raise BadRequestException("The selected user does not have the auditor role")
    if auditor.id == requester_id:
        raise BadRequestException("The campaign owner cannot be invited as an auditor")

    existing_result = await session.exec(
        select(CampaignAuditor).where(
            CampaignAuditor.campaign_id == campaign_id,
            CampaignAuditor.auditor_id == auditor.id,
        )
    )
    if existing_result.one_or_none() is not None:
        raise ConflictException("This auditor is already assigned to the campaign")

    session.add(CampaignAuditor(campaign_id=campaign_id, auditor_id=auditor.id))
    await session.commit()
    logger.info(
        "campaign_auditor_added",
        campaign_id=str(campaign_id),
        requester_id=str(requester_id),
        auditor_id=str(auditor.id),
    )
    return CampaignAuditorRead(auditor_id=auditor.id, username=auditor.username)


async def remove_campaign_auditor(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
    auditor_id: UUID,
) -> None:
    result = await session.exec(
        select(CampaignAuditor, Campaign.status)
        .join(Campaign, col(Campaign.id) == col(CampaignAuditor.campaign_id))
        .where(
            CampaignAuditor.campaign_id == campaign_id,
            CampaignAuditor.auditor_id == auditor_id,
            Campaign.requester_id == requester_id,
        )
    )
    assignment_row = result.one_or_none()
    if assignment_row is None:
        raise CampaignNotFoundException()
    assignment, campaign_status = assignment_row
    if campaign_status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    await session.delete(assignment)
    await session.commit()
    logger.info(
        "campaign_auditor_removed",
        campaign_id=str(campaign_id),
        requester_id=str(requester_id),
        auditor_id=str(auditor_id),
    )

async def update_campaign(session: AsyncSession, campaign_update: CampaignUpdate, campaign_id: UUID, requester_id: UUID):

    result = await session.exec(select(Campaign).where(Campaign.id == campaign_id, Campaign.requester_id == requester_id))
    db_campaign = result.one_or_none()

    if not db_campaign:
        logger.warning("campaign_update_failed_not_found", campaign_id=str(campaign_id), requester_id=str(requester_id))
        raise CampaignNotFoundException()

    if db_campaign.status not in {CampaignStatus.DRAFT, CampaignStatus.PAUSED}:
        raise CampaignNotDraft()

    update_data = campaign_update.model_dump(exclude_unset=True)

    for key, value in update_data.items():
        setattr(db_campaign, key, value)

    session.add(db_campaign)
    await session.commit()
    await session.refresh(db_campaign)
    logger.info("campaign_updated", campaign_id=str(campaign_id), requester_id=str(requester_id))

    return await _campaign_read(session, db_campaign)


def fetch_campaign_acceptance_policy_config() -> CampaignAcceptancePolicyConfig:
    return CampaignAcceptancePolicyConfig()


async def delete_campaign(session: AsyncSession, campaign_id: UUID, requester_id: UUID):

    result = await session.exec(
        select(Campaign)
        .where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
        .with_for_update()
    )
    db_campaign = result.one_or_none()

    if not db_campaign:
        logger.warning("campaign_delete_failed_not_found", campaign_id=str(campaign_id), requester_id=str(requester_id))
        raise CampaignNotFoundException()
    if db_campaign.status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    pending_result = await session.exec(
        select(func.count())
        .select_from(TaskAssignment)
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            Task.campaign_id == campaign_id,
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
    )
    if pending_result.one():
        raise ConflictException(
            "A campaign cannot be deleted while assignments are still open"
        )

    from src.app.modules.tasks.services.task_crud import (
        delete_task_and_preserve_assignment_history,
    )

    task_result = await session.exec(
        select(Task).where(Task.campaign_id == campaign_id)
    )
    for task in task_result.all():
        await delete_task_and_preserve_assignment_history(session, task)

    auditor_result = await session.exec(
        select(CampaignAuditor).where(CampaignAuditor.campaign_id == campaign_id)
    )
    for auditor_assignment in auditor_result.all():
        await session.delete(auditor_assignment)

    await session.delete(db_campaign)
    await session.commit()
    logger.info("campaign_deleted", campaign_id=str(campaign_id), requester_id=str(requester_id))



async def activate_campaign(session: AsyncSession, campaign_id: UUID, requester_id: UUID):
    result = await session.exec(select(Campaign).options(selectinload(Campaign.tasks)).where(Campaign.id == campaign_id, Campaign.requester_id == requester_id).with_for_update())
    campaign = result.one_or_none()

    if not campaign:
        logger.warning("campaign_activation_failed_not_found", campaign_id=str(campaign_id), requester_id=str(requester_id))
        raise CampaignNotFoundException()

    if campaign.requester_id != requester_id:
        raise CampaignNotFoundException()

    if campaign.status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    active_tasks = await _validate_campaign_tasks_ready(session, campaign.id)

    required_budget = sum(
        (task.reward * task.required_assignments for task in active_tasks),
        start=Decimal(0),
    )
    if required_budget > 0:
        await lock_funds(
            session=session,
            user_id=campaign.requester_id,
            amount=required_budget,
            reference_id=campaign.id,
            commit=False,
        )

    campaign.status = CampaignStatus.ACTIVE
    campaign.locked_budget = required_budget
    session.add(campaign)
    await session.commit()
    await session.refresh(campaign)
    logger.info(
        "campaign_activated",
        campaign_id=str(campaign.id),
        requester_id=str(requester_id),
        locked_budget=str(required_budget),
    )

    return await _campaign_read(session, campaign)


async def pause_campaign(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
) -> CampaignRead:
    result = await session.exec(
        select(Campaign)
        .where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
        .with_for_update()
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status != CampaignStatus.ACTIVE:
        raise CampaignNotDraft()

    now = datetime.now(timezone.utc)
    campaign.status = CampaignStatus.PAUSED
    campaign.pause_requested_at = now
    campaign.paused_at = now
    open_budget = await _campaign_open_assignment_budget(session, campaign.id)
    await _release_campaign_budget_to(
        session,
        campaign,
        open_budget,
        f"Release unused funds for paused campaign {campaign.id}",
    )
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_read(session, campaign)


async def resume_campaign(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
) -> CampaignRead:
    result = await session.exec(
        select(Campaign)
        .options(selectinload(cast(Any, Campaign.tasks)))
        .where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
        .with_for_update()
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status != CampaignStatus.PAUSED:
        raise CampaignNotDraft()
    active_tasks = await _validate_campaign_tasks_ready(session, campaign.id)
    tasks_result = await session.exec(
        select(Task).where(Task.campaign_id == campaign.id)
    )
    tasks = list(tasks_result.all())
    task_ids = [task.id for task in tasks]
    accepted_result = await session.exec(
        select(TaskAssignment.task_id, func.count())
        .where(
            TaskAssignment.task_id.in_(task_ids),
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
        )
        .group_by(TaskAssignment.task_id)
    )
    accepted_counts = dict(accepted_result.all())
    open_counts_result = await session.exec(
        select(TaskAssignment.task_id, func.count())
        .where(
            TaskAssignment.task_id.in_(task_ids),
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
        .group_by(TaskAssignment.task_id)
    )
    open_counts = dict(open_counts_result.all())
    active_task_ids = {task.id for task in active_tasks}
    required_budget = sum(
        (
            task.reward
            * (
                max(
                    task.required_assignments - accepted_counts.get(task.id, 0),
                    open_counts.get(task.id, 0),
                )
                if task.id in active_task_ids
                else open_counts.get(task.id, 0)
            )
            for task in tasks
        ),
        start=Decimal(0),
    )
    additional_budget = required_budget - Decimal(campaign.locked_budget)
    if additional_budget > 0:
        await lock_funds(
            session=session,
            user_id=campaign.requester_id,
            amount=additional_budget,
            description=f"Lock funds for resumed campaign {campaign.id}",
            commit=False,
        )
    elif additional_budget < 0:
        await _release_campaign_budget_to(
            session,
            campaign,
            required_budget,
            f"Release excess funds for resumed campaign {campaign.id}",
        )
    campaign.status = CampaignStatus.ACTIVE
    campaign.locked_budget = required_budget
    campaign.pause_requested_at = None
    campaign.paused_at = None
    session.add(campaign)
    await session.commit()
    await session.refresh(campaign)
    logger.info(
        "campaign_resumed",
        campaign_id=str(campaign.id),
        requester_id=str(requester_id),
        locked_budget=str(required_budget),
    )
    return await _campaign_read(session, campaign)


async def end_campaign(
    session: AsyncSession,
    campaign_id: UUID,
    requester_id: UUID,
) -> CampaignRead:
    result = await session.exec(
        select(Campaign)
        .where(
            Campaign.id == campaign_id,
            Campaign.requester_id == requester_id,
        )
        .with_for_update()
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()
    if campaign.status != CampaignStatus.PAUSED:
        raise CampaignNotDraft()

    campaign.status = CampaignStatus.ENDING
    open_budget = await _campaign_open_assignment_budget(session, campaign.id)
    await _release_campaign_budget_to(
        session,
        campaign,
        open_budget,
        f"Release unused funds for ending campaign {campaign.id}",
    )
    pending_count_result = await session.exec(
        select(func.count())
        .select_from(TaskAssignment)
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            Task.campaign_id == campaign.id,
            TaskAssignment.status.in_(OPEN_ASSIGNMENT_STATUSES),
        )
    )
    if pending_count_result.one() == 0:
        campaign.status = CampaignStatus.FINISHED
        campaign.completed_at = datetime.now(timezone.utc)
    session.add(campaign)
    await session.commit()
    await session.refresh(campaign)
    logger.info(
        "campaign_ending_requested",
        campaign_id=str(campaign.id),
        requester_id=str(requester_id),
        status=campaign.status.value,
    )
    return await _campaign_read(session, campaign)