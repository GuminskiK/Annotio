from fastapi import APIRouter
from sqlmodel import col, select

from src.app.core.config import settings
from src.app.core.encryption import decode_key, decrypt_text
from src.app.deps.dbs import db_session
from src.app.deps.users import AdminUser
from src.app.modules.finance.models.PendingStripeAccountClosure import PendingStripeAccountClosure
from src.app.modules.monitoring.models.Privacy import PrivacyMonitoringRead
from src.app.modules.monitoring.services.privacy_monitoring import (
    fetch_privacy_monitoring,
)

router = APIRouter(prefix="/privacy", tags=["Privacy monitoring"])


@router.get("", response_model=PrivacyMonitoringRead)
async def get_privacy_monitoring(session: db_session, admin: AdminUser):
    return await fetch_privacy_monitoring(session)


@router.get("/stripe-closures")
async def get_stripe_closures(session: db_session, admin: AdminUser):
    result = await session.exec(
        select(PendingStripeAccountClosure).order_by(col(PendingStripeAccountClosure.created_at).desc())
    )
    key = decode_key(settings.EMAIL_ENCRYPTION_KEY)
    return [
        {
            "id": item.id,
            "account_id": decrypt_text(
                item.encrypted_account_id, key, b"annotio:stripe-account-closure:v1"
            ),
            "created_at": item.created_at,
            "next_attempt_at": item.next_attempt_at,
            "waiting_since": item.waiting_since,
            "failure_count": item.failure_count,
            "last_error": item.last_error,
        }
        for item in result.all()
    ]
