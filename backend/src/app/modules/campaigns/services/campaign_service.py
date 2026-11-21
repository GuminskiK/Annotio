from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import CampaignNotDraft, CampaignNotFoundException
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignCreate,
    CampaignUpdate,
    CampaignStatus,
)
from src.app.modules.finance.services.transaction_service import lock_funds
from decimal import Decimal
from sqlalchemy.orm import selectinload
from src.app.core.logger import get_logger

logger = get_logger(__name__)

async def create_campaign(session: AsyncSession, campaign: CampaignCreate, user_id: UUID):
    
    data = campaign.model_dump(exclude={"client_id"})
    db_campaign = Campaign(**data, client_id=user_id)
    session.add(db_campaign)
    await session.commit()
    await session.refresh(db_campaign)
    logger.info("campaign_created", campaign_id=str(db_campaign.id), client_id=str(user_id))

    return db_campaign


async def fetch_campaign_by_id(session: AsyncSession, campaign_id: UUID):

    result = await session.exec(select(Campaign).where(Campaign.id == campaign_id))
    campaign = result.one_or_none()

    if not campaign:
        raise CampaignNotFoundException()

    return campaign


async def fetch_user_campaigns(session: AsyncSession, client_id: UUID):

    result = await session.exec(select(Campaign).where(Campaign.client_id == client_id))
    return result.all()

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