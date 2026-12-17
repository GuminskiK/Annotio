from datetime import datetime, timezone
from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.logger import get_logger
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
    PaymentOperationType,
)
from src.app.modules.finance.services.transaction_service import (
    record_deposit,
)

logger = get_logger(__name__)


async def handle_stripe_checkout_event(
    session: AsyncSession,
    event_type: str,
    checkout: dict,
) -> bool:
    metadata = checkout.get("metadata") or {}
    operation_id_value = metadata.get("payment_operation_id")
    if not isinstance(operation_id_value, str):
        logger.warning(
            "stripe_checkout_event_missing_operation_id", event_type=event_type
        )
        return False
    try:
        operation_id = UUID(operation_id_value)
    except ValueError:
        logger.warning(
            "stripe_checkout_event_invalid_operation_id", event_type=event_type
        )
        return False

    result = await session.exec(
        select(PaymentOperation)
        .where(PaymentOperation.id == operation_id)
        .with_for_update()
    )
    operation = result.one_or_none()
    checkout_id = checkout.get("id")
    if (
        operation is None
        or operation.provider != "stripe"
        or operation.type != PaymentOperationType.DEPOSIT
        or not isinstance(checkout_id, str)
        or not checkout_id.startswith("cs_")
        or (
            operation.provider_reference is not None
            and operation.provider_reference != checkout_id
        )
    ):
        logger.warning(
            "stripe_checkout_event_does_not_match_operation",
            event_type=event_type,
            operation_id=operation_id_value,
        )
        return False

    if operation.status == PaymentOperationStatus.COMPLETED:
        return True

    if event_type in {
        "checkout.session.expired",
        "checkout.session.async_payment_failed",
    }:
        if operation.status == PaymentOperationStatus.FAILED:
            return True
        operation.status = PaymentOperationStatus.FAILED
        operation.completed_at = datetime.now(timezone.utc)
        operation.checkout_url = None
        session.add(operation)
        await session.commit()
        return True

    if event_type not in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    }:
        return False
    if (
        event_type == "checkout.session.completed"
        and checkout.get("payment_status") != "paid"
    ):
        return True

    expected_amount = int(operation.amount * 100)
    if (
        checkout.get("amount_total") != expected_amount
        or checkout.get("currency") != "pln"
        or checkout.get("payment_status") != "paid"
    ):
        logger.error(
            "stripe_checkout_payment_mismatch",
            operation_id=str(operation.id),
            expected_amount=expected_amount,
            received_amount=checkout.get("amount_total"),
            currency=checkout.get("currency"),
        )
        return False

    await record_deposit(
        session,
        operation.user_id,
        operation.amount,
        reference_id=operation.id,
        description=f"Stripe payment operation {operation.id}",
        commit=False,
    )
    operation.status = PaymentOperationStatus.COMPLETED
    operation.provider_reference = checkout_id
    operation.requires_admin_approval = False
    operation.completed_at = datetime.now(timezone.utc)
    operation.checkout_url = None
    session.add(operation)
    await session.commit()
    logger.info(
        "stripe_deposit_completed",
        operation_id=str(operation.id),
        user_id=str(operation.user_id),
        amount=str(operation.amount),
    )
    return True
