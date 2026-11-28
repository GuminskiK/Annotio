from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import BadRequestException
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
)
from src.app.modules.auth.models.Users import User
from src.app.modules.finance.services.transaction_service import (
    record_deposit,
    record_withdrawal,
)
from src.app.modules.finance.utils.finance_utils import _validate_amount
from src.app.core.logger import get_logger

logger = get_logger(__name__)


async def create_payment_operation(
    session: AsyncSession,
    user_id: UUID,
    operation_type: str,
    amount: Decimal,
    idempotency_key: str,
    provider: str = "manual",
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
        from src.app.modules.finance.models.PaymentOperation import PaymentOperationType
        parsed_type = PaymentOperationType(operation_type)
    except ValueError as error:
        raise BadRequestException("Unsupported payment operation type") from error

    operation = PaymentOperation(
        user_id=user_id,
        amount=amount,
        type=parsed_type,
        provider=provider,
        idempotency_key=idempotency_key,
    )
    session.add(operation)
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
        await record_withdrawal(
            session,
            operation.user_id,
            operation.amount,
            reference_id=operation.id,
            description=f"Payment operation {operation.id}",
            commit=False,
            approved_over_limit=True,
        )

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
        .where(PaymentOperation.status == PaymentOperationStatus.PENDING)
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
            "provider_reference": operation.provider_reference,
            "created_at": operation.created_at,
            "completed_at": operation.completed_at,
        }
        for operation, username in result.all()
    ]