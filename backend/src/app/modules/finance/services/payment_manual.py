from datetime import datetime, timezone
from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.exceptions import BadRequestException
from src.app.core.logger import get_logger
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
)
from src.app.modules.finance.services.payment_reservation import (
    _settle_withdrawal_reservation,
)
from src.app.modules.finance.services.transaction_service import record_deposit

logger = get_logger(__name__)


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
    if (
        operation.provider != "manual"
        or settings.STRIPE_CONNECT_ENABLED
        or not settings.MANUAL_PAYMENT_TEST_MODE
    ):
        raise BadRequestException("Manual test payments are disabled")
    if operation.status == PaymentOperationStatus.COMPLETED:
        logger.info(
            "payment_operation_already_completed", operation_id=str(operation_id)
        )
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
