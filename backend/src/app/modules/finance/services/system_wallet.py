import secrets
from decimal import Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.system_account import SYSTEM_EMAIL, SYSTEM_USER_ID, SYSTEM_USERNAME
from src.app.core.exceptions import BadRequestException
from src.app.modules.auth.models.Users import User
from src.app.modules.auth.utils.auth_utils import get_password_hash
from src.app.modules.auth.utils.email_crypto import encrypt_email
from src.app.modules.auth.utils.users_utils import get_blind_index
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.models.SystemWalletTransfer import SystemWalletTransfer

async def get_system_wallet(session: AsyncSession) -> Wallet:
    result = await session.exec(
        select(User).where(User.id == SYSTEM_USER_ID).with_for_update()
    )
    user = result.one_or_none()
    if user is None:
        try:
            async with session.begin_nested():
                user = User(
                    id=SYSTEM_USER_ID,
                    username=SYSTEM_USERNAME,
                    email=encrypt_email(SYSTEM_EMAIL),
                    email_blind_index=get_blind_index(SYSTEM_EMAIL),
                    hashed_password=get_password_hash(secrets.token_urlsafe(64)),
                    roles=[],
                    is_activated=False,
                    is_blocked=True,
                    is_anonymized=True,
                )
                session.add(user)
                await session.flush()
                session.add(Wallet(user_id=SYSTEM_USER_ID))
                await session.flush()
        except IntegrityError as error:
            result = await session.exec(
                select(User).where(User.id == SYSTEM_USER_ID).with_for_update()
            )
            user = result.one_or_none()
            if user is None:
                raise RuntimeError("Cannot create the system account") from error

    if (
        not user.is_blocked
        or user.is_activated
        or not user.is_anonymized
        or user.is_superuser
        or user.roles
    ):
        raise RuntimeError("The system account is not safely configured")
    wallet_result = await session.exec(
        select(Wallet).where(Wallet.user_id == SYSTEM_USER_ID).with_for_update()
    )
    wallet = wallet_result.one_or_none()
    if wallet is None:
        raise RuntimeError("The system wallet is missing")
    return wallet


async def transfer_wallet_to_system(
    session: AsyncSession, user_id: UUID
) -> SystemWalletTransfer:
    if user_id == SYSTEM_USER_ID:
        raise BadRequestException("The system wallet cannot transfer to itself")
    system_wallet = await get_system_wallet(session)
    result = await session.exec(
        select(Wallet).where(Wallet.user_id == user_id).with_for_update()
    )
    wallet = result.one_or_none()
    if wallet is None:
        raise RuntimeError("The closing account has no wallet")
    result = await session.exec(
        select(SystemWalletTransfer).where(SystemWalletTransfer.source_user_id == user_id)
    )
    existing = result.one_or_none()
    if existing is not None:
        if wallet.available_balance != 0 or wallet.locked_balance != 0:
            raise RuntimeError("The transferred wallet received additional funds")
        return existing
    available = Decimal(wallet.available_balance)
    locked = Decimal(wallet.locked_balance)
    if available < 0 or locked < 0:
        raise BadRequestException("Negative balances require manual reconciliation")
    system_wallet.available_balance += available
    system_wallet.locked_balance += locked
    wallet.available_balance = Decimal(0)
    wallet.locked_balance = Decimal(0)
    transfer = SystemWalletTransfer(
        source_user_id=user_id,
        available_amount=available,
        locked_amount=locked,
    )
    session.add_all([wallet, system_wallet, transfer])
    await session.flush()
    return transfer
