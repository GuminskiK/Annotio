from uuid import NAMESPACE_URL, UUID, uuid5

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import BadRequestException
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
)
from src.app.modules.finance.models.Transaction import Transaction, TransactionType
from src.app.modules.finance.services.transaction_service import (
    record_withdrawal,
    release_funds,
)


def _reservation_reference(operation_id: UUID) -> UUID:
    return uuid5(NAMESPACE_URL, f"payment-operation-reservation:{operation_id}")


async def _release_withdrawal_reservation(
    session: AsyncSession,
    operation: PaymentOperation,
) -> Transaction:
    reservation_result = await session.exec(
        select(Transaction).where(
            Transaction.reference_id == _reservation_reference(operation.id)
        )
    )
    reservation = reservation_result.one_or_none()
    if (
        reservation is None
        or reservation.wallet_id != operation.user_id
        or reservation.amount != operation.amount
        or reservation.type != TransactionType.LOCK_FUNDS
    ):
        raise BadRequestException("Payment operation reservation is invalid")

    existing_result = await session.exec(
        select(Transaction).where(Transaction.reference_id == operation.id)
    )
    existing_transaction = existing_result.one_or_none()
    if existing_transaction is not None:
        if (
            existing_transaction.wallet_id != operation.user_id
            or existing_transaction.amount != operation.amount
            or existing_transaction.type != TransactionType.RELEASE_FUNDS
        ):
            raise BadRequestException(
                "Payment operation already belongs to another transaction"
            )
        return existing_transaction

    return await release_funds(
        session,
        operation.user_id,
        operation.amount,
        reference_id=operation.id,
        description=f"Release failed payment operation {operation.id}",
        commit=False,
    )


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
            raise BadRequestException(
                "Payment operation already belongs to another transaction"
            )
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
