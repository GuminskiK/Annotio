from uuid import UUID

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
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
    CampaignStatus,
)


logger = get_logger(__name__)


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
