import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlmodel import select

from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.deps.dbs import db_deps
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
    PaymentOperationType,
)
from src.app.modules.finance.services.payment_operation_service import (
    create_checkout_for_payment_operation,
    handle_stripe_checkout_event,
    process_stripe_withdrawal,
)
from src.app.modules.finance.services.stripe_connect_service import get_checkout_session

logger = get_logger(__name__)


async def reconcile_payment_operation(operation_id: UUID) -> None:
    async with db_deps.AsyncSessionLocal() as session:
        operation = await session.get(PaymentOperation, operation_id)
        if (
            operation is None
            or operation.status != PaymentOperationStatus.PENDING
            or operation.provider != "stripe"
        ):
            return
        if operation.type == PaymentOperationType.WITHDRAWAL:
            await process_stripe_withdrawal(session, operation.id)
            return
        if not operation.provider_reference:
            operation, _ = await create_checkout_for_payment_operation(
                session, operation.id, operation.user_id
            )
        if not operation.provider_reference:
            raise ValueError("Stripe checkout reference is missing")
        checkout = await get_checkout_session(operation.provider_reference)
        if checkout.get("payment_status") == "paid":
            event_type = "checkout.session.completed"
        elif checkout.get("status") == "expired":
            event_type = "checkout.session.expired"
        else:
            return
        if not await handle_stripe_checkout_event(session, event_type, checkout):
            raise ValueError("Stripe checkout did not match the payment operation")


async def reconcile_pending_payments() -> None:
    if not settings.STRIPE_CONNECT_ENABLED:
        return
    cutoff = datetime.now(timezone.utc) - timedelta(
        minutes=settings.STRIPE_RECONCILIATION_MIN_AGE_MINUTES
    )
    async with db_deps.AsyncSessionLocal() as session:
        result = await session.exec(
            select(PaymentOperation.id).where(
                PaymentOperation.provider == "stripe",
                PaymentOperation.status == PaymentOperationStatus.PENDING,
                PaymentOperation.created_at < cutoff,
            )
        )
        operation_ids = result.all()
    for operation_id in operation_ids:
        try:
            await reconcile_payment_operation(operation_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "stripe_payment_reconciliation_failed", operation_id=str(operation_id)
            )


async def reconciliation_worker() -> None:
    while True:
        try:
            await reconcile_pending_payments()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("stripe_reconciliation_worker_failed")
        await asyncio.sleep(settings.STRIPE_RECONCILIATION_INTERVAL_SECONDS)
