from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.datetime_utils import as_utc
from src.app.core.exceptions import BadRequestException
from src.app.core.logger import get_logger
from src.app.modules.auth.models.Users import User
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
    PaymentOperationType,
)
from src.app.modules.finance.services.stripe_connect_service import (
    StripeAPIError,
    create_checkout_session,
    create_connected_transfer,
    get_connected_account_status,
    get_operation_transfers,
)
from src.app.modules.finance.services.transaction_service import (
    lock_funds,
)
from src.app.modules.finance.utils.finance_utils import _validate_amount

from src.app.modules.finance.services.payment_reservation import (
    _release_withdrawal_reservation,
    _reservation_reference,
    _settle_withdrawal_reservation,
)
from src.app.modules.finance.services.payment_manual import (
    complete_payment_operation as complete_payment_operation,
)
from src.app.modules.finance.services.payment_checkout_events import (
    handle_stripe_checkout_event as handle_stripe_checkout_event,
)

logger = get_logger(__name__)


def _ensure_safe_stripe_retry(operation: PaymentOperation) -> None:
    created_at = as_utc(operation.created_at)
    if datetime.now(timezone.utc) - created_at >= timedelta(hours=23):
        logger.error(
            "stripe_operation_requires_manual_reconciliation",
            operation_id=str(operation.id),
        )
        raise BadRequestException(
            "Payment requires manual reconciliation before retrying"
        )


async def create_payment_operation(
    session: AsyncSession,
    user_id: UUID,
    operation_type: str,
    amount: Decimal,
    idempotency_key: str,
    provider: str = "manual",
) -> PaymentOperation:
    """Create a pending operation requested by the frontend."""
    user_result = await session.exec(
        select(User).where(User.id == user_id).with_for_update()
    )
    user = user_result.one_or_none()
    if (
        user is None
        or user.is_blocked
        or user.is_anonymized
        or user.deletion_requested_at is not None
    ):
        raise BadRequestException("Account is not available for payment operations")
    amount = _validate_amount(amount)
    if not idempotency_key.strip():
        raise BadRequestException("Idempotency key is required")

    existing = await session.exec(
        select(PaymentOperation).where(
            PaymentOperation.idempotency_key == idempotency_key,
            PaymentOperation.user_id == user_id,
        )
    )
    previous_operation = existing.one_or_none()
    if previous_operation is not None:
        if (
            previous_operation.amount != amount
            or previous_operation.type.value != operation_type
        ):
            logger.warning(
                "payment_operation_idempotency_conflict",
                user_id=str(user_id),
                idempotency_key=idempotency_key,
                operation_type=operation_type,
                amount=str(amount),
            )
            raise BadRequestException("Idempotency key belongs to another operation")
        logger.info(
            "payment_operation_idempotency_reused",
            user_id=str(user_id),
            operation_id=str(previous_operation.id),
            idempotency_key=idempotency_key,
        )
        return previous_operation

    if amount > settings.MAX_PAYMENT_OPERATION_AMOUNT:
        raise BadRequestException(
            f"Payment amount exceeds the maximum of {settings.MAX_PAYMENT_OPERATION_AMOUNT} PLN"
        )

    try:
        parsed_type = PaymentOperationType(operation_type)
    except ValueError as error:
        raise BadRequestException("Unsupported payment operation type") from error

    operation = PaymentOperation(
        user_id=user_id,
        amount=amount,
        type=parsed_type,
        provider=provider,
        idempotency_key=idempotency_key,
        requires_admin_approval=False,
    )
    session.add(operation)
    await session.flush()

    if parsed_type == PaymentOperationType.WITHDRAWAL:
        await lock_funds(
            session,
            user_id,
            amount,
            reference_id=_reservation_reference(operation.id),
            description=f"Reserve funds for payment operation {operation.id}",
            commit=False,
        )

    await session.commit()
    await session.refresh(operation)
    logger.info(
        "payment_operation_created",
        operation_id=str(operation.id),
        user_id=str(user_id),
        operation_type=operation.type.value,
        amount=str(amount),
        idempotency_key=idempotency_key,
        provider=provider,
    )
    return operation


async def create_checkout_for_payment_operation(
    session: AsyncSession,
    operation_id: UUID,
    owner_id: UUID,
) -> tuple[PaymentOperation, str]:
    result = await session.exec(
        select(PaymentOperation)
        .where(
            PaymentOperation.id == operation_id,
            PaymentOperation.user_id == owner_id,
        )
        .with_for_update()
    )
    operation = result.one_or_none()
    if operation is None:
        raise BadRequestException("Payment operation not found")
    if (
        operation.provider != "stripe"
        or operation.type != PaymentOperationType.DEPOSIT
        or operation.status != PaymentOperationStatus.PENDING
    ):
        raise BadRequestException("This payment operation is not ready for checkout")
    if operation.checkout_url:
        return operation, operation.checkout_url

    if operation.amount > settings.MAX_PAYMENT_OPERATION_AMOUNT:
        raise BadRequestException("Payment exceeds the current operation limit")
    _ensure_safe_stripe_retry(operation)
    checkout = await create_checkout_session(
        operation.id,
        int(operation.amount * 100),
        idempotency_key=f"annotio-checkout-{operation.id}",
    )
    operation.provider_reference = checkout["id"]
    operation.checkout_url = checkout["url"]
    session.add(operation)
    await session.commit()
    await session.refresh(operation)
    return operation, checkout["url"]


async def _transfer_reserved_withdrawal(
    session: AsyncSession,
    operation: PaymentOperation,
) -> PaymentOperation:
    user = await session.get(User, operation.user_id)
    if user is None:
        raise BadRequestException("Payment operation user not found")
    if not user.stripe_account_id:
        raise BadRequestException("Connect a payout account before withdrawing funds")

    transfers = await get_operation_transfers(operation.id)
    if len(transfers) > 1:
        logger.error(
            "stripe_multiple_operation_transfers", operation_id=str(operation.id)
        )
        raise BadRequestException("Payment requires manual reconciliation")
    if transfers:
        transfer = transfers[0]
        transfer_id = transfer.get("id")
        if (
            not isinstance(transfer_id, str)
            or not transfer_id.startswith("tr_")
            or transfer.get("amount") != int(operation.amount * 100)
            or transfer.get("currency") != "pln"
            or transfer.get("destination") != user.stripe_account_id
            or (transfer.get("metadata") or {}).get("payment_operation_id")
            != str(operation.id)
            or transfer.get("reversed")
            or transfer.get("amount_reversed", 0) != 0
        ):
            logger.error("stripe_transfer_mismatch", operation_id=str(operation.id))
            raise BadRequestException("Payment requires manual reconciliation")
    else:
        if operation.amount > settings.MAX_PAYMENT_OPERATION_AMOUNT:
            raise BadRequestException("Payment exceeds the current operation limit")
        _ensure_safe_stripe_retry(operation)
        account_status = await get_connected_account_status(user.stripe_account_id)
        if not account_status["payouts_enabled"]:
            raise BadRequestException(
                "Complete Stripe payout account verification first"
            )
        try:
            transfer_id = await create_connected_transfer(
                operation.id,
                user.stripe_account_id,
                int(operation.amount * 100),
            )
        except StripeAPIError as error:
            if error.stripe_code != "balance_insufficient":
                raise
            await _release_withdrawal_reservation(session, operation)
            operation.status = PaymentOperationStatus.FAILED
            operation.completed_at = datetime.now(timezone.utc)
            session.add(operation)
            await session.commit()
            await session.refresh(operation)
            logger.warning("stripe_withdrawal_insufficient_platform_balance", operation_id=str(operation.id))
            return operation
    await _settle_withdrawal_reservation(session, operation)
    operation.provider_reference = transfer_id
    operation.requires_admin_approval = False
    operation.status = PaymentOperationStatus.COMPLETED
    operation.completed_at = datetime.now(timezone.utc)
    session.add(operation)
    await session.commit()
    await session.refresh(operation)
    logger.info(
        "stripe_withdrawal_transferred",
        operation_id=str(operation.id),
        user_id=str(operation.user_id),
        transfer_id=transfer_id,
        amount=str(operation.amount),
    )
    return operation


async def process_stripe_withdrawal(
    session: AsyncSession,
    operation_id: UUID,
    owner_id: UUID | None = None,
) -> PaymentOperation:
    filters = [PaymentOperation.id == operation_id]
    if owner_id is not None:
        filters.append(PaymentOperation.user_id == owner_id)
    result = await session.exec(
        select(PaymentOperation).where(*filters).with_for_update()
    )
    operation = result.one_or_none()
    if operation is None:
        raise BadRequestException("Payment operation not found")
    if (
        operation.provider == "stripe"
        and operation.type == PaymentOperationType.WITHDRAWAL
        and operation.status == PaymentOperationStatus.COMPLETED
    ):
        return operation
    if (
        operation.provider != "stripe"
        or operation.type != PaymentOperationType.WITHDRAWAL
        or operation.status != PaymentOperationStatus.PENDING
    ):
        raise BadRequestException("This withdrawal is not ready to process")
    return await _transfer_reserved_withdrawal(session, operation)
