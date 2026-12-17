from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.encryption import decode_key, decrypt_text
from src.app.core.logger import get_logger
from src.app.modules.auth.models.Users import User
from src.app.modules.finance.models.PendingStripeAccountClosure import PendingStripeAccountClosure
from src.app.modules.finance.services.stripe_connect_service import (
    StripeAPIError,
    close_connected_account,
    get_connected_account_payouts,
    retrieve_connected_account,
)
from src.app.modules.notifications.models.Notifications import Notification

logger = get_logger(__name__)
WAIT_CODES = {"cannot_delete_account_with_balance", "pending_transactions_cannot_be_deleted"}


async def notify_admins(session: AsyncSession, message: str) -> bool:
    result = await session.exec(select(User.id).where(col(User.is_superuser).is_(True)))
    recipients = list(result.all())
    if not recipients:
        logger.error("stripe_alert_has_no_administrator")
        return False
    session.add_all([Notification(recipient_user_id=user_id, message=message) for user_id in recipients])
    return True


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


async def _waiting(session: AsyncSession, item: PendingStripeAccountClosure, now: datetime, reason: str) -> None:
    item.failure_count = 0
    item.error_alerted = False
    item.last_error = reason
    if item.waiting_since is None:
        item.waiting_since = now
    if not item.waiting_alerted and now - _utc(item.waiting_since) >= timedelta(
        days=settings.STRIPE_CLOSURE_WAIT_ALERT_DAYS
    ):
        item.waiting_alerted = await notify_admins(
            session, f"Stripe account closure {item.id} has been waiting for at least {settings.STRIPE_CLOSURE_WAIT_ALERT_DAYS} days. Review it in Privacy monitoring."
        )


async def process_stripe_closure(session: AsyncSession, item_id: UUID, now: datetime) -> bool:
    result = await session.exec(
        select(PendingStripeAccountClosure)
        .where(PendingStripeAccountClosure.id == item_id)
        .with_for_update(skip_locked=True)
    )
    item = result.one_or_none()
    if item is None:
        await session.rollback()
        return False
    if item.next_attempt_at is not None and _utc(item.next_attempt_at) > now:
        await session.rollback()
        return False

    item.next_attempt_at = now + timedelta(hours=settings.STRIPE_CLOSURE_RETRY_HOURS)
    try:
        account_id = decrypt_text(
            item.encrypted_account_id,
            decode_key(settings.EMAIL_ENCRYPTION_KEY),
            b"annotio:stripe-account-closure:v1",
        )
        if not account_id.startswith("acct_"):
            raise ValueError("Invalid Stripe account identifier")
        account = await retrieve_connected_account(account_id)
        if account.get("closed") is True:
            await session.delete(item)
            await session.commit()
            return True
        configurations = account.get("applied_configurations")
        if not isinstance(configurations, list) or not configurations or any(
            value not in {"recipient", "merchant", "customer"} for value in configurations
        ):
            raise ValueError("Invalid Stripe account configurations")
        payouts = await get_connected_account_payouts(account_id)
        if payouts and payouts[0]["status"] == "failed":
            await _waiting(session, item, now, "payout_failed")
            if not item.payout_alerted:
                item.payout_alerted = await notify_admins(
                    session, f"Stripe payout failed for account closure {item.id}. Review it in Privacy monitoring."
                )
        elif any(payout["status"] in {"pending", "in_transit"} for payout in payouts):
            item.payout_alerted = False
            await _waiting(session, item, now, "payout_pending")
        else:
            item.payout_alerted = False
            await close_connected_account(account_id, configurations)
            verified = await retrieve_connected_account(account_id)
            if verified.get("closed") is not True:
                raise ValueError("Stripe account closure could not be verified")
            await session.delete(item)
            await session.commit()
            return True
    except StripeAPIError as error:
        if error.stripe_code in WAIT_CODES:
            await _waiting(session, item, now, "stripe_balance_or_pending_resources")
        else:
            item.failure_count += 1
            item.last_error = "stripe_api_error"
            logger.exception("stripe_account_closure_attempt_failed", closure_id=str(item.id))
    except Exception:
        item.failure_count += 1
        item.last_error = "closure_check_failed"
        logger.exception("stripe_account_closure_attempt_failed", closure_id=str(item.id))

    if item.failure_count >= settings.STRIPE_CLOSURE_FAILURE_ALERT_COUNT and not item.error_alerted:
        item.error_alerted = await notify_admins(
            session, f"Stripe account closure {item.id} failed at least {settings.STRIPE_CLOSURE_FAILURE_ALERT_COUNT} times. Review it in Privacy monitoring."
        )
    session.add(item)
    await session.commit()
    return False


async def process_stripe_closures(session: AsyncSession, now: datetime) -> int:
    if not settings.STRIPE_CONNECT_ENABLED:
        return 0
    result = await session.exec(select(PendingStripeAccountClosure.id))
    item_ids = list(result.all())
    closed = 0
    for item_id in item_ids:
        if await process_stripe_closure(session, item_id, now):
            closed += 1
    return closed
