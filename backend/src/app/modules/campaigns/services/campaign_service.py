from uuid import UUID

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import (
    CampaignNotDraft,
    CampaignNotFoundException,
    ConflictException,
)
from src.app.core.logger import get_logger
from src.app.modules.campaigns.models.CampaignAuditor import (
    CampaignAuditor,
)
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignAcceptancePolicyConfig,
    CampaignCreate,
    CampaignStatus,
    CampaignUpdate,
)
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
)
from src.app.modules.tasks.models.Tasks import Task

from src.app.modules.campaigns.services.campaign_auditors import (
    add_campaign_auditor as add_campaign_auditor,
    fetch_campaign_auditors as fetch_campaign_auditors,
    remove_campaign_auditor as remove_campaign_auditor,
)
from src.app.modules.campaigns.services.campaign_budget import (
    _campaign_open_assignment_budget as _campaign_open_assignment_budget,
    _release_campaign_budget_to as _release_campaign_budget_to,
)
from src.app.modules.campaigns.services.campaign_lifecycle_worker import (
    advance_campaign_lifecycle as advance_campaign_lifecycle,
    release_assignment_reserve_if_campaign_stopped as release_assignment_reserve_if_campaign_stopped,
)
from src.app.modules.campaigns.services.campaign_read import (
    _campaign_read,
    fetch_worker_campaign_view as fetch_worker_campaign_view,
)
from src.app.modules.campaigns.services.campaign_transitions import (
    activate_campaign as activate_campaign,
    end_campaign as end_campaign,
    pause_campaign as pause_campaign,
    resume_campaign as resume_campaign,
)

logger = get_logger(__name__)


async def create_campaign(
    session: AsyncSession, campaign: CampaignCreate, user_id: UUID
):

    data = campaign.model_dump(exclude={"requester_id"})
    db_campaign = Campaign(**data, requester_id=user_id)
    session.add(db_campaign)
    await session.commit()
    await session.refresh(db_campaign)
    logger.info(
        "campaign_created", campaign_id=str(db_campaign.id), requester_id=str(user_id)
    )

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


async def fetch_user_campaigns(session: AsyncSession, requester_id: UUID):

    result = await session.exec(
        select(Campaign).where(Campaign.requester_id == requester_id)
    )
    return [await _campaign_read(session, campaign) for campaign in result.all()]


async def update_campaign(
    session: AsyncSession,
    campaign_update: CampaignUpdate,
    campaign_id: UUID,
    requester_id: UUID,
):

    result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id, Campaign.requester_id == requester_id
        )
    )
    db_campaign = result.one_or_none()

    if not db_campaign:
        logger.warning(
            "campaign_update_failed_not_found",
            campaign_id=str(campaign_id),
            requester_id=str(requester_id),
        )
        raise CampaignNotFoundException()

    if db_campaign.status not in {CampaignStatus.DRAFT, CampaignStatus.PAUSED}:
        raise CampaignNotDraft()

    update_data = campaign_update.model_dump(exclude_unset=True)

    for key, value in update_data.items():
        setattr(db_campaign, key, value)

    session.add(db_campaign)
    await session.commit()
    await session.refresh(db_campaign)
    logger.info(
        "campaign_updated", campaign_id=str(campaign_id), requester_id=str(requester_id)
    )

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
        logger.warning(
            "campaign_delete_failed_not_found",
            campaign_id=str(campaign_id),
            requester_id=str(requester_id),
        )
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

    from backend.src.app.modules.tasks.services.task.task_crud import (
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
    logger.info(
        "campaign_deleted", campaign_id=str(campaign_id), requester_id=str(requester_id)
    )
