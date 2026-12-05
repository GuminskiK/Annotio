from datetime import datetime, timezone
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.exceptions import BadRequestException
from src.app.core.logger import get_logger
from src.app.modules.auth.models.Users import User
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
    PaymentOperationType,
)
from src.app.modules.finance.models.Transaction import Transaction, TransactionType
from src.app.modules.finance.services.stripe_connect_service import (
    create_checkout_session,
    create_connected_transfer,
    get_connected_account_status,
)
from src.app.modules.finance.services.transaction_service import (
    lock_funds,
    record_deposit,
    record_withdrawal,
    release_funds,
)
from src.app.modules.finance.utils.finance_utils import _validate_amount
from src.app.modules.notifications.models.Notifications import Notification

logger = get_logger(__name__)

def _reservation_reference(operation_id: UUID) -> UUID:
    return uuid5(NAMESPACE_URL, f"payment-operation-reservation:{operation_id}")


async def create_payment_operation(
    session: AsyncSession,
    user_id: UUID,
    operation_type: str,
    amount: Decimal,
    idempotency_key: str,
    provider: str = "manual",
    requires_admin_approval: bool = True,
) -> PaymentOperation:
    """Create a pending operation requested by the frontend."""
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
        if previous_operation.amount != amount or previous_operation.type.value != operation_type:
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
        requires_admin_approval=requires_admin_approval,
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

    if amount > Decimal(str(settings.MAX_WITHDRAWAL_AMOUNT_WITHOUT_APPROVAL)):
        admins_result = await session.exec(
            select(User).where(User.is_superuser.is_(True))
        )
        session.add_all(
            [
                Notification(
                    recipient_user_id=admin.id,
                    sender_user_id=user_id,
                    message=(
                        f"Payment operation {operation.id} requires review: "
                        f"{parsed_type.value} PLN {amount:.2f}."
                    ),
                )
                for admin in admins_result.all()
            ]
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
        requires_admin_approval=requires_admin_approval,
    )
    return operation


async def _settle_withdrawal_reservation(
    session: AsyncSession,
    operation: PaymentOperation,
) -> Transaction:
    existing_result = await session.exec(
        select(Transaction).where(Transaction.reference_id == operation.id)
    )
    existing_transaction = existing_result.one_or_none()
    if existing_transaction is not None:
        if (
            existing_transaction.wallet_id != operation.user_id
            or existing_transaction.amount != operation.amount
            or existing_transaction.type != TransactionType.WITHDRAWAL
        ):
            raise BadRequestException("Payment operation already belongs to another transaction")
        return existing_transaction

    reservation_reference = _reservation_reference(operation.id)
    reservation_result = await session.exec(
        select(Transaction).where(Transaction.reference_id == reservation_reference)
    )
    reservation = reservation_result.one_or_none()
    if reservation is None:
        return await record_withdrawal(
            session,
            operation.user_id,
            operation.amount,
            reference_id=operation.id,
            description=f"Payment operation {operation.id}",
            commit=False,
            approved_over_limit=True,
        )

    if (
        reservation.wallet_id != operation.user_id
        or reservation.amount != operation.amount
        or reservation.type != TransactionType.LOCK_FUNDS
    ):
        raise BadRequestException("Payment operation reservation is invalid")

    from src.app.modules.finance.utils.finance_utils import _get_wallet_for_update

    wallet = await _get_wallet_for_update(session, operation.user_id)
    if wallet.locked_balance < operation.amount:
        raise BadRequestException("Reserved withdrawal balance is unavailable")
    wallet.locked_balance -= operation.amount
    transaction = Transaction(
        wallet_id=wallet.user_id,
        amount=operation.amount,
        type=TransactionType.WITHDRAWAL,
        reference_id=operation.id,
        description=f"Payment operation {operation.id}",
    )
    session.add(transaction)
    return transaction


async def _release_withdrawal_reservation(
    session: AsyncSession,
    operation: PaymentOperation,
) -> None:
    reservation_result = await session.exec(
        select(Transaction).where(
            Transaction.reference_id == _reservation_reference(operation.id)
        )
    )
    reservation = reservation_result.one_or_none()
    if reservation is None:
        return
    if (
        reservation.wallet_id != operation.user_id
        or reservation.amount != operation.amount
        or reservation.type != TransactionType.LOCK_FUNDS
    ):
        raise BadRequestException("Payment operation reservation is invalid")

    release_reference = uuid5(
        NAMESPACE_URL,
        f"payment-operation-release:{operation.id}",
    )
    await release_funds(
        session,
        operation.user_id,
        operation.amount,
        reference_id=release_reference,
        description=f"Release rejected payment operation {operation.id}",
        commit=False,
    )


async def complete_payment_operation(
    session: AsyncSession,
    operation_id: UUID,
    provider_reference: str | None = None,
) -> PaymentOperation:
    """Complete a trusted operation and create its immutable ledger entry."""
    result = await session.exec(
        select(PaymentOperation)
        .where(PaymentOperation.id == operation_id)
        .with_for_update()
    )
    operation = result.one_or_none()
    if operation is None:
        raise BadRequestException("Payment operation not found")
    if operation.status == PaymentOperationStatus.COMPLETED:
        logger.info("payment_operation_already_completed", operation_id=str(operation_id))
        return operation
    if operation.status == PaymentOperationStatus.FAILED:
        raise BadRequestException("Payment operation has already failed")

    if operation.type.value == "DEPOSIT":
        await record_deposit(
            session,
            operation.user_id,
            operation.amount,
            reference_id=operation.id,
            description=f"Payment operation {operation.id}",
            commit=False,
        )
    else:
        await _settle_withdrawal_reservation(session, operation)

    operation.status = PaymentOperationStatus.COMPLETED
    operation.provider_reference = provider_reference
    operation.completed_at = datetime.now(timezone.utc)
    session.add(operation)
    await session.commit()
    await session.refresh(operation)
    logger.info(
        "payment_operation_completed",
        operation_id=str(operation.id),
        user_id=str(operation.user_id),
        operation_type=operation.type.value,
        amount=str(operation.amount),
        provider_reference=provider_reference,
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
        or operation.requires_admin_approval
    ):
        raise BadRequestException("This payment operation is not ready for checkout")
    if operation.checkout_url:
        return operation, operation.checkout_url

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

    account_status = await get_connected_account_status(user.stripe_account_id)
    if not account_status["payouts_enabled"]:
        raise BadRequestException("Complete Stripe payout account verification first")

    transfer_id = await create_connected_transfer(
        operation.id,
        user.stripe_account_id,
        int(operation.amount * 100),
    )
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
        select(PaymentOperation)
        .where(*filters)
        .with_for_update()
    )
    operation = result.one_or_none()
    if operation is None:
        raise BadRequestException("Payment operation not found")
    if (
        operation.provider != "stripe"
        or operation.type != PaymentOperationType.WITHDRAWAL
        or operation.status != PaymentOperationStatus.PENDING
        or operation.requires_admin_approval
    ):
        raise BadRequestException("This withdrawal is not ready to process")
    return await _transfer_reserved_withdrawal(session, operation)


async def approve_stripe_payment_operation(
    session: AsyncSession,
    operation_id: UUID,
) -> PaymentOperation:
    result = await session.exec(
        select(PaymentOperation)
        .where(PaymentOperation.id == operation_id)
        .with_for_update()
    )
    operation = result.one_or_none()
    if operation is None:
        raise BadRequestException("Payment operation not found")
    if (
        operation.provider != "stripe"
        or operation.status != PaymentOperationStatus.PENDING
        or not operation.requires_admin_approval
    ):
        raise BadRequestException("This payment operation is not awaiting approval")

    if operation.type == PaymentOperationType.DEPOSIT:
        operation.requires_admin_approval = False
        session.add(operation)
        await session.commit()
        await session.refresh(operation)
        return operation
    return await _transfer_reserved_withdrawal(session, operation)


async def handle_stripe_checkout_event(
    session: AsyncSession,
    event_type: str,
    checkout: dict,
) -> bool:
    metadata = checkout.get("metadata") or {}
    operation_id_value = metadata.get("payment_operation_id")
    if not isinstance(operation_id_value, str):
        logger.warning("stripe_checkout_event_missing_operation_id", event_type=event_type)
        return False
    try:
        operation_id = UUID(operation_id_value)
    except ValueError:
        logger.warning("stripe_checkout_event_invalid_operation_id", event_type=event_type)
        return False

    result = await session.exec(
        select(PaymentOperation)
        .where(PaymentOperation.id == operation_id)
        .with_for_update()
    )
    operation = result.one_or_none()
    if (
        operation is None
        or operation.provider != "stripe"
        or operation.type != PaymentOperationType.DEPOSIT
        or operation.provider_reference != checkout.get("id")
    ):
        logger.warning(
            "stripe_checkout_event_does_not_match_operation",
            event_type=event_type,
            operation_id=operation_id_value,
        )
        return False

    if operation.status != PaymentOperationStatus.PENDING:
        return True

    if event_type in {"checkout.session.expired", "checkout.session.async_payment_failed"}:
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
    if event_type == "checkout.session.completed" and checkout.get("payment_status") != "paid":
        return True

    expected_amount = int(operation.amount * 100)
    if (
        checkout.get("amount_total") != expected_amount
        or checkout.get("currency") != "pln"
        or operation.requires_admin_approval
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


async def reject_payment_operation(
    session: AsyncSession,
    operation_id: UUID,
) -> PaymentOperation:
    result = await session.exec(
        select(PaymentOperation)
        .where(PaymentOperation.id == operation_id)
        .with_for_update()
    )
    operation = result.one_or_none()
    if operation is None:
        raise BadRequestException("Payment operation not found")
    if operation.status != PaymentOperationStatus.PENDING:
        raise BadRequestException("Only pending payment operations can be rejected")

    if operation.type == PaymentOperationType.WITHDRAWAL:
        await _release_withdrawal_reservation(session, operation)
    operation.status = PaymentOperationStatus.FAILED
    operation.completed_at = datetime.now(timezone.utc)
    session.add(operation)
    await session.commit()
    await session.refresh(operation)
    logger.info(
        "payment_operation_rejected",
        operation_id=str(operation.id),
        user_id=str(operation.user_id),
        operation_type=operation.type.value,
        amount=str(operation.amount),
    )
    return operation


async def fetch_pending_payment_operations(
    session: AsyncSession,
) -> list[dict]:
    result = await session.exec(
        select(PaymentOperation, User.username)
        .join(User, col(User.id) == col(PaymentOperation.user_id))
        .where(
            PaymentOperation.status == PaymentOperationStatus.PENDING,
            PaymentOperation.requires_admin_approval.is_(True),
        )
        .order_by(col(PaymentOperation.created_at).asc())
    )
    return [
        {
            "id": operation.id,
            "user_id": operation.user_id,
            "username": username,
            "amount": operation.amount,
            "type": operation.type,
            "status": operation.status,
            "provider": operation.provider,
            "requires_admin_approval": operation.requires_admin_approval,
            "provider_reference": operation.provider_reference,
            "checkout_url": operation.checkout_url,
            "created_at": operation.created_at,
            "completed_at": operation.completed_at,
        }
        for operation, username in result.all()
    ]