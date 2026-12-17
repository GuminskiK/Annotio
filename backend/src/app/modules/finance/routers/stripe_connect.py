import stripe
from fastapi import APIRouter, HTTPException, Request

from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.deps.dbs import db_session
from src.app.deps.users import WorkerUser
from src.app.modules.auth.models.Users import User
from src.app.modules.auth.utils.email_crypto import decrypt_email
from src.app.modules.finance.services.payment_operation_service import (
    handle_stripe_checkout_event,
)
from src.app.modules.finance.services.stripe_payout_events import handle_failed_payout
from src.app.modules.finance.services.stripe_connect_service import (
    create_connected_account,
    create_onboarding_link,
    get_connected_account_status,
    verify_connect_webhook_event,
    verify_webhook_event,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/stripe-connect", tags=["stripe-connect"])
webhook_router = APIRouter(prefix="/stripe", tags=["stripe-webhooks"])


@router.get("/status")
async def get_stripe_connect_status(session: db_session, user: WorkerUser):
    status = {
        "enabled": settings.STRIPE_CONNECT_ENABLED,
        "manual_test_mode": settings.MANUAL_PAYMENT_TEST_MODE and not settings.STRIPE_CONNECT_ENABLED,
        "connected": False,
        "payouts_enabled": False,
        "currently_due": [],
        "max_payment_operation_amount": str(settings.MAX_PAYMENT_OPERATION_AMOUNT),
    }
    if not settings.STRIPE_CONNECT_ENABLED:
        return status

    account_owner = await session.get(User, user.user_id)
    if account_owner is None or not account_owner.stripe_account_id:
        return status

    return {
        **status,
        **await get_connected_account_status(account_owner.stripe_account_id),
    }


@router.post("/onboarding")
async def start_connect_onboarding(session: db_session, user: WorkerUser):
    if not settings.STRIPE_CONNECT_ENABLED:
        raise HTTPException(status_code=404, detail="Stripe Connect is disabled")

    account_owner = await session.get(User, user.user_id)
    if account_owner is None:
        raise HTTPException(status_code=404, detail="User not found")
    if not account_owner.stripe_account_id:
        account_owner.stripe_account_id = await create_connected_account(
            account_owner.id,
            decrypt_email(str(account_owner.email)),
            account_owner.username,
        )
        session.add(account_owner)
        await session.commit()
        await session.refresh(account_owner)

    link = await create_onboarding_link(
        account_owner.stripe_account_id,
        settings.FRONTEND_URL,
    )
    return {"url": link}


@webhook_router.post("/webhook")
async def receive_stripe_webhook(request: Request, session: db_session):
    if not settings.STRIPE_CONNECT_ENABLED:
        raise HTTPException(status_code=404, detail="Stripe Connect is disabled")
    signature = request.headers.get("stripe-signature")
    if not signature:
        raise HTTPException(status_code=400, detail="Missing Stripe signature")

    payload = await request.body()
    try:
        event = verify_webhook_event(payload, signature)
    except (ValueError, stripe.SignatureVerificationError) as error:
        logger.warning("stripe_webhook_signature_invalid")
        raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature") from error

    event_type = event.get("type")
    if not isinstance(event_type, str):
        raise HTTPException(status_code=400, detail="Invalid Stripe event")

    if event_type in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "checkout.session.async_payment_failed",
        "checkout.session.expired",
    }:
        checkout = event.get("data", {}).get("object")
        if checkout is None:
            raise HTTPException(status_code=400, detail="Invalid Stripe checkout event")
        handled = await handle_stripe_checkout_event(session, event_type, checkout)
        if not handled:
            raise HTTPException(status_code=503, detail="Stripe event could not be reconciled")
        return {"received": True, "handled": True}

    logger.info("stripe_webhook_event_ignored", event_type=event_type)
    return {"received": True, "handled": False}


@webhook_router.post("/connect-webhook")
async def receive_stripe_connect_webhook(request: Request, session: db_session):
    if not settings.STRIPE_CONNECT_ENABLED:
        raise HTTPException(status_code=404, detail="Stripe Connect is disabled")
    signature = request.headers.get("stripe-signature")
    if not signature:
        raise HTTPException(status_code=400, detail="Missing Stripe signature")
    try:
        event = verify_connect_webhook_event(await request.body(), signature)
    except (ValueError, stripe.SignatureVerificationError) as error:
        logger.warning("stripe_connect_webhook_signature_invalid")
        raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature") from error
    if event.get("type") == "payout.failed":
        try:
            await handle_failed_payout(session, event)
        except ValueError as error:
            logger.warning("stripe_invalid_payout_event")
            raise HTTPException(status_code=400, detail="Invalid Stripe payout event") from error
        return {"received": True, "handled": True}
    logger.info("stripe_connect_webhook_event_ignored", event_type=event.get("type"))
    return {"received": True, "handled": False}
