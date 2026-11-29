from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from sqlalchemy.orm import selectinload
from sqlmodel import col, select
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
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.campaigns.models.CampaignAuditor import (
    CampaignAuditor,
    CampaignAuditorRead,
)
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignCreate,
    CampaignStatus,
    CampaignUpdate,
    WorkerCampaignView,
)
from src.app.modules.finance.services.transaction_service import lock_funds
from src.app.modules.tasks.services.stats import fetch_public_campaign_stats

logger = get_logger(__name__)

async def create_campaign(session: AsyncSession, campaign: CampaignCreate, user_id: UUID):
    
    data = campaign.model_dump(exclude={"client_id"})
    db_campaign = Campaign(**data, client_id=user_id)
    session.add(db_campaign)
    await session.commit()
    await session.refresh(db_campaign)
    logger.info("campaign_created", campaign_id=str(db_campaign.id), client_id=str(user_id))

    return db_campaign


async def fetch_campaign_by_id(
    session: AsyncSession,
    campaign_id: UUID,
    user_id: UUID,
    is_admin: bool = False,
):

    result = await session.exec(select(Campaign).where(Campaign.id == campaign_id))
    campaign = result.one_or_none()

    if not campaign or (campaign.client_id != user_id and not is_admin):
        raise CampaignNotFoundException()

    return campaign


async def fetch_worker_campaign_view(
    session: AsyncSession,
    campaign_id: UUID,
) -> WorkerCampaignView:
    result = await session.exec(
        select(Campaign)
        .options(
            selectinload(cast(Any, Campaign.client)).selectinload(
                cast(Any, User.quality_metric)
            )
        )
        .where(
            Campaign.id == campaign_id,
            Campaign.status == CampaignStatus.ACTIVE,
        )
    )
    campaign = result.one_or_none()
    if campaign is None:
        raise CampaignNotFoundException()

    creator = campaign.client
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


async def fetch_user_campaigns(session: AsyncSession, client_id: UUID):

    result = await session.exec(select(Campaign).where(Campaign.client_id == client_id))
    return result.all()


async def fetch_campaign_auditors(
    session: AsyncSession,
    campaign_id: UUID,
    client_id: UUID,
) -> list[CampaignAuditorRead]:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.client_id == client_id,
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
    client_id: UUID,
    username: str,
) -> CampaignAuditorRead:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.client_id == client_id,
        )
    )
    if campaign_result.one_or_none() is None:
        raise CampaignNotFoundException()

    user_result = await session.exec(select(User).where(User.username == username))
    auditor = user_result.one_or_none()
    if auditor is None:
        raise UserNotFoundException()
    if Role.AUDITOR not in auditor.roles:
        raise BadRequestException("The selected user does not have the auditor role")
    if auditor.id == client_id:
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
        client_id=str(client_id),
        auditor_id=str(auditor.id),
    )
    return CampaignAuditorRead(auditor_id=auditor.id, username=auditor.username)


async def remove_campaign_auditor(
    session: AsyncSession,
    campaign_id: UUID,
    client_id: UUID,
    auditor_id: UUID,
) -> None:
    result = await session.exec(
        select(CampaignAuditor)
        .join(Campaign, col(Campaign.id) == col(CampaignAuditor.campaign_id))
        .where(
            CampaignAuditor.campaign_id == campaign_id,
            CampaignAuditor.auditor_id == auditor_id,
            Campaign.client_id == client_id,
        )
    )
    assignment = result.one_or_none()
    if assignment is None:
        raise CampaignNotFoundException()

    await session.delete(assignment)
    await session.commit()
    logger.info(
        "campaign_auditor_removed",
        campaign_id=str(campaign_id),
        client_id=str(client_id),
        auditor_id=str(auditor_id),
    )

async def update_campaign(session: AsyncSession, campaign_update: CampaignUpdate, campaign_id: UUID, client_id: UUID):

    result = await session.exec(select(Campaign).where(Campaign.id == campaign_id, Campaign.client_id == client_id))
    db_campaign = result.one_or_none()

    if not db_campaign:
        logger.warning("campaign_update_failed_not_found", campaign_id=str(campaign_id), client_id=str(client_id))
        raise CampaignNotFoundException()

    if db_campaign.status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    update_data = campaign_update.model_dump(exclude_unset=True)

    for key, value in update_data.items():
        setattr(db_campaign, key, value)

    session.add(db_campaign)
    await session.commit()
    await session.refresh(db_campaign)
    logger.info("campaign_updated", campaign_id=str(campaign_id), client_id=str(client_id))

    return db_campaign


async def delete_campaign(session: AsyncSession, campaign_id: UUID, client_id: UUID):

    result = await session.exec(select(Campaign).where(Campaign.id == campaign_id, Campaign.client_id == client_id))
    db_campaign = result.one_or_none()

    if not db_campaign:
        logger.warning("campaign_delete_failed_not_found", campaign_id=str(campaign_id), client_id=str(client_id))
        raise CampaignNotFoundException()

    await session.delete(db_campaign)
    await session.commit()
    logger.info("campaign_deleted", campaign_id=str(campaign_id), client_id=str(client_id))



async def activate_campaign(session: AsyncSession, campaign_id: UUID, client_id: UUID):
    result = await session.exec(select(Campaign).options(selectinload(Campaign.tasks)).where(Campaign.id == campaign_id, Campaign.client_id == client_id).with_for_update())
    campaign = result.one_or_none()

    if not campaign:
        logger.warning("campaign_activation_failed_not_found", campaign_id=str(campaign_id), client_id=str(client_id))
        raise CampaignNotFoundException()

    if campaign.client_id != client_id:
        raise CampaignNotFoundException()

    if campaign.status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    required_budget = sum(
    (task.reward * task.required_assignments for task in campaign.tasks),
    start=Decimal("0"),
)
    await lock_funds(
        session=session,
        user_id=campaign.client_id,
        amount= required_budget,
        reference_id=campaign.id,
        commit=False
    )

    campaign.status = CampaignStatus.ACTIVE
    campaign.locked_budget = required_budget
    session.add(campaign)
    await session.commit()
    await session.refresh(campaign)
    logger.info(
        "campaign_activated",
        campaign_id=str(campaign.id),
        client_id=str(client_id),
        locked_budget=str(required_budget),
    )

    return campaign