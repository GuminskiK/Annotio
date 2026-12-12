from decimal import Decimal
from uuid import UUID, NAMESPACE_URL, uuid5

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.auth.models.Users import User
from src.app.modules.finance.models.Wallet import Wallet
from src.app.core.config import settings
from src.app.core.exceptions import BadRequestException, UserNotFoundException, WalletNotFoundException, CampaignNotFoundException
from src.app.modules.finance.models.Transaction import Transaction, TransactionType
from src.app.modules.finance.utils.finance_utils import (
    _get_wallet_for_update,
    _validate_amount,
)
from src.app.core.logger import get_logger

logger = get_logger(__name__)


async def record_deposit(
    session: AsyncSession,
    user_id: UUID,
    amount: Decimal,
    reference_id: UUID | None = None,
    description: str | None = None,
    commit: bool = True,
) -> Transaction:
    """Credit a wallet after a trusted payment confirmation."""
    amount = _validate_amount(amount)
    wallet = await _get_wallet_for_update(session, user_id)

    if reference_id is not None:
        existing = await session.exec(
            select(Transaction).where(Transaction.reference_id == reference_id)
        )
        previous_transaction = existing.one_or_none()
        if previous_transaction is not None:
            if previous_transaction.wallet_id != wallet.user_id:
                raise BadRequestException("Reference already belongs to another wallet")
            if previous_transaction.amount != amount or previous_transaction.type != TransactionType.DEPOSIT:
                raise BadRequestException("Reference already belongs to another transaction")
            return previous_transaction

    wallet.available_balance += amount

    transaction = Transaction(
        wallet_id=wallet.user_id,
        amount=amount,
        type=TransactionType.DEPOSIT,
        reference_id=reference_id,
        description=description,
    )
    session.add(transaction)
    if commit:
        await session.commit()
        await session.refresh(transaction)
    logger.info(
        "wallet_deposit_recorded",
        transaction_id=str(transaction.id),
        wallet_id=str(wallet.user_id),
        amount=str(amount),
        reference_id=str(reference_id) if reference_id else None,
    )
    return transaction

async def record_withdrawal(
    session: AsyncSession,
    user_id: UUID,
    amount: Decimal,
    reference_id: UUID | None = None,
    description: str | None = None,
    commit: bool = True,
    approved_over_limit: bool = False,
) -> Transaction:
    """Debit a wallet after a trusted payment confirmation."""
    amount = _validate_amount(amount)
    wallet = await _get_wallet_for_update(session, user_id)

    if reference_id is not None:
        existing = await session.exec(
            select(Transaction).where(Transaction.reference_id == reference_id)
        )
        previous_transaction = existing.one_or_none()
        if previous_transaction is not None:
            if previous_transaction.wallet_id != wallet.user_id:
                raise BadRequestException("Reference already belongs to another wallet")
            if previous_transaction.amount != amount or previous_transaction.type != TransactionType.WITHDRAWAL:
                raise BadRequestException("Reference already belongs to another transaction")
            return previous_transaction

    if wallet.available_balance < amount:
        raise BadRequestException("Insufficient available balance")

    if (
        amount > Decimal(str(settings.MAX_WITHDRAWAL_AMOUNT_WITHOUT_APPROVAL))
        and not approved_over_limit
    ):
        raise BadRequestException("Withdrawal amount exceeds the maximum allowed without approval")

    wallet.available_balance -= amount

    transaction = Transaction(
        wallet_id=wallet.user_id,
        amount=amount,
        type=TransactionType.WITHDRAWAL,
        reference_id=reference_id,
        description=description,
    )
    session.add(transaction)
    if commit:
        await session.commit()
        await session.refresh(transaction)
    logger.info(
        "wallet_withdrawal_recorded",
        transaction_id=str(transaction.id),
        wallet_id=str(wallet.user_id),
        amount=str(amount),
        reference_id=str(reference_id) if reference_id else None,
    )
    return transaction


async def lock_funds(
    session: AsyncSession,
    user_id: UUID,
    amount: Decimal,
    reference_id: UUID | None = None,
    description: str | None = None,
    commit: bool = True,
) -> Transaction:
    """Move funds from available to locked balance atomically."""
    amount = _validate_amount(amount)
    wallet = await _get_wallet_for_update(session, user_id)
    if wallet.available_balance < amount:
        raise BadRequestException("Insufficient available balance")

    wallet.available_balance -= amount
    wallet.locked_balance += amount
    transaction = Transaction(
        wallet_id=wallet.user_id,
        amount=amount,
        type=TransactionType.LOCK_FUNDS,
        reference_id=reference_id,
        description=description,
    )
    session.add(transaction)
    if commit:
        await session.commit()
        await session.refresh(transaction)
    logger.info(
        "wallet_funds_locked",
        transaction_id=str(transaction.id),
        wallet_id=str(wallet.user_id),
        amount=str(amount),
        reference_id=str(reference_id) if reference_id else None,
    )
    return transaction


async def release_funds(
    session: AsyncSession,
    user_id: UUID,
    amount: Decimal,
    reference_id: UUID | None = None,
    description: str | None = None,
    commit: bool = True,
) -> Transaction:
    """Return locked funds to the available balance atomically."""
    amount = _validate_amount(amount)
    wallet = await _get_wallet_for_update(session, user_id)
    if wallet.locked_balance < amount:
        raise BadRequestException("Insufficient locked balance")

    wallet.locked_balance -= amount
    wallet.available_balance += amount
    transaction = Transaction(
        wallet_id=wallet.user_id,
        amount=amount,
        type=TransactionType.RELEASE_FUNDS,
        reference_id=reference_id,
        description=description,
    )
    session.add(transaction)
    if commit:
        await session.commit()
        await session.refresh(transaction)
    logger.info(
        "wallet_funds_released",
        transaction_id=str(transaction.id),
        wallet_id=str(wallet.user_id),
        amount=str(amount),
        reference_id=str(reference_id) if reference_id else None,
    )
    return transaction

async def pay_the_worker(
    session: AsyncSession,
    worker_id: UUID,
    campaign_id: UUID,
    amount: Decimal,
    reference_id: UUID,
    commit: bool = True,
) -> Transaction:
    
    amount = _validate_amount(amount)
    existing = await session.exec(
        select(Transaction).where(
            Transaction.reference_id == reference_id,
            Transaction.type == TransactionType.PAYOUT,
        )
    )
    existing_transaction = existing.one_or_none()
    if existing_transaction is not None:
        logger.info(
            "worker_payout_already_processed",
            worker_id=str(worker_id),
            campaign_id=str(campaign_id),
            reference_id=str(reference_id),
            transaction_id=str(existing_transaction.id),
        )
        return existing_transaction

    db_campaign = await session.exec(select(Campaign).where(Campaign.id == campaign_id).with_for_update())
    campaign = db_campaign.one_or_none()

    if not campaign:
        raise CampaignNotFoundException()
    
    # to nie powinno móc się wydarzyć
    if campaign.locked_budget < amount:
        raise BadRequestException("Insufficient locked balance")

    requester_wallet = await _get_wallet_for_update(session, campaign.requester_id)
    if requester_wallet.locked_balance < amount:
        raise BadRequestException("Insufficient locked wallet balance")

    worker_wallet = await _get_wallet_for_update(session, worker_id)

    campaign.locked_budget -= amount
    requester_wallet.locked_balance -= amount
    worker_wallet.available_balance += amount

    release_reference = uuid5(NAMESPACE_URL, f"requester-release:{reference_id}")
    session.add(Transaction(
        wallet_id=requester_wallet.user_id,
        amount=amount,
        type=TransactionType.RELEASE_FUNDS,
        reference_id=release_reference,
        description="Release campaign funds for accepted task",
    ))

    transaction = Transaction(
        wallet_id=worker_wallet.user_id,
        amount=amount,
        type=TransactionType.PAYOUT,
        reference_id=reference_id,
        description="Task payout",
    )
    
    session.add(transaction)
    if commit:
        await session.commit()
        await session.refresh(transaction)
    logger.info(
        "worker_paid",
        worker_id=str(worker_id),
        campaign_id=str(campaign_id),
        amount=str(amount),
        assignment_id=str(reference_id),
        transaction_id=str(transaction.id),
    )
    return transaction