import re

import stripe
from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.modules.auth.models.Users import User
from src.app.modules.finance.models.StripeEventReceipt import StripeEventReceipt
from src.app.modules.finance.services.stripe_closure_worker import notify_admins
from src.app.modules.notifications.models.Notifications import Notification


async def handle_failed_payout(session: AsyncSession, event: dict | stripe.StripeObject) -> None:
    if isinstance(event, stripe.StripeObject):
        event = event.to_dict()
    event_id = event.get("id")
    account_id = event.get("account")
    payout = (event.get("data") or {}).get("object")
    if (
        not isinstance(event_id, str)
        or not re.fullmatch(r"evt_[A-Za-z0-9_]+", event_id)
        or not isinstance(account_id, str)
        or not re.fullmatch(r"acct_[A-Za-z0-9_]+", account_id)
        or not isinstance(payout, dict)
        or payout.get("status") != "failed"
    ):
        raise ValueError("Invalid Stripe payout failure event")
    if await session.get(StripeEventReceipt, event_id) is not None:
        return
    try:
        async with session.begin_nested():
            session.add(StripeEventReceipt(event_id=event_id))
            await session.flush()
    except IntegrityError:
        return

    result = await session.exec(select(User).where(User.stripe_account_id == account_id))
    user = result.one_or_none()
    if user is not None:
        session.add(Notification(
            recipient_user_id=user.id,
            message="A Stripe bank payout failed. Contact support to resolve your payout details.",
        ))
    if not await notify_admins(
        session,
        f"A Stripe bank payout failed for connected account {account_id}. Review it in the Stripe dashboard.",
    ):
        raise RuntimeError("Cannot notify an administrator about a failed payout")
    await session.commit()
