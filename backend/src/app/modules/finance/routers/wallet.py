from fastapi import APIRouter
from sqlmodel import col, select
from src.app.core.exceptions import WalletNotFoundException
from src.app.deps.dbs import db_session
from src.app.deps.users import AdminUser, CurrentUser
from src.app.modules.finance.models.Wallet import Wallet, WalletRead
from src.app.modules.finance.models.SystemWalletTransfer import SystemWalletTransfer
from src.app.modules.finance.services.system_wallet import get_system_wallet

router = APIRouter(prefix="/wallet", tags=["wallet"])


@router.get("/system/transfers", response_model=list[SystemWalletTransfer])
async def get_platform_transfers(session: db_session, admin: AdminUser):
    result = await session.exec(
        select(SystemWalletTransfer)
        .order_by(col(SystemWalletTransfer.created_at).desc())
        .limit(100)
    )
    return result.all()


@router.get("/system", response_model=WalletRead)
async def get_platform_wallet(session: db_session, admin: AdminUser):
    wallet = await get_system_wallet(session)
    await session.commit()
    return wallet


@router.get("", response_model=WalletRead)
async def get_wallet(session: db_session, user: CurrentUser):
    result = await session.exec(select(Wallet).where(Wallet.user_id == user.user_id))
    wallet = result.one_or_none()
    if wallet is None:
        raise WalletNotFoundException()
    return wallet