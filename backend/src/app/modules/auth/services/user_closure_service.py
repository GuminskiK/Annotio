from datetime import datetime, timezone
from uuid import UUID

import redis.asyncio as redis
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    ForbiddenException,
    UserNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.auth.models.Users import (
    User,
)
from src.app.modules.finance.models.Wallet import Wallet

from src.app.modules.auth.services.user_service_common import (
    _user_read_with_plaintext_email,
)
from src.app.modules.monitoring.services.privacy_anonymization import (
    pseudonymize_account,
)

logger = get_logger(__name__)


async def remove_user(
    redis_client: redis.Redis,
    session: AsyncSession,
    user_id: UUID,
    is_admin: bool = False,
):
    if user_id == SYSTEM_USER_ID:
        raise ForbiddenException("The system account cannot be deleted")
    user_result = await session.exec(
        select(User).where(User.id == user_id).with_for_update()
    )
    user = user_result.one_or_none()
    if not user:
        logger.warning("user_remove_failed_not_found", user_id=user_id)
        raise UserNotFoundException()
    if user.is_superuser:
        raise ForbiddenException("Superuser accounts cannot be deleted")

    from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
    from src.app.modules.campaigns.services.campaign_service import (
        _campaign_open_assignment_budget,
        _release_campaign_budget_to,
    )
    from src.app.modules.finance.models.PaymentOperation import (
        PaymentOperation,
        PaymentOperationStatus,
    )
    from src.app.modules.tasks.models.TaskAssignments import (
        OPEN_ASSIGNMENT_STATUSES,
        TaskAssignment,
    )

    campaigns_result = await session.exec(
        select(Campaign).where(Campaign.requester_id == user_id).with_for_update()
    )
    campaigns = list(campaigns_result.all())
    if is_admin:
        wallet_result = await session.exec(
            select(Wallet).where(Wallet.user_id == user_id).with_for_update()
        )
        wallet = wallet_result.one_or_none()
        pending = await session.exec(
            select(PaymentOperation.id)
            .where(
                PaymentOperation.user_id == user_id,
                PaymentOperation.status == PaymentOperationStatus.PENDING,
            )
            .limit(1)
        )
        open_assignment = await session.exec(
            select(TaskAssignment.id)
            .where(
                TaskAssignment.worker_id == user_id,
                col(TaskAssignment.status).in_(OPEN_ASSIGNMENT_STATUSES),
            )
            .limit(1)
        )
        if (
            wallet is None
            or wallet.available_balance != 0
            or wallet.locked_balance != 0
            or pending.first() is not None
            or open_assignment.first() is not None
            or any(campaign.status != CampaignStatus.FINISHED for campaign in campaigns)
        ):
            raise ForbiddenException(
                "An administrator cannot forfeit or settle a user's funds"
            )

    if user.deletion_requested_at is None:
        user.deletion_requested_at = datetime.now(timezone.utc)
    user.closure_confirmed = True
    user.is_blocked = True
    session.add(user)
    for campaign in campaigns:
        if campaign.status == CampaignStatus.ACTIVE:
            campaign.status = CampaignStatus.PAUSED
            campaign.pause_requested_at = user.deletion_requested_at
            campaign.paused_at = user.deletion_requested_at
            retained = await _campaign_open_assignment_budget(session, campaign.id)
            await _release_campaign_budget_to(
                session,
                campaign,
                retained,
                f"Pause closing account campaign {campaign.id}",
            )
    await pseudonymize_account(
        session,
        redis_client,
        user,
        datetime.now(timezone.utc),
    )
    await session.commit()

    logger.info("user_deletion_requested", user_id=str(user.id))
    return _user_read_with_plaintext_email(user)
