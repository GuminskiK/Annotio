from fastapi import APIRouter

from src.app.deps.dbs import db_session
from src.app.deps.users import AdminUser
from src.app.modules.monitoring.models.Privacy import PrivacyMonitoringRead
from src.app.modules.monitoring.services.privacy_monitoring import (
    fetch_privacy_monitoring,
)

router = APIRouter(prefix="/privacy", tags=["Privacy monitoring"])


@router.get("", response_model=PrivacyMonitoringRead)
async def get_privacy_monitoring(session: db_session, admin: AdminUser):
    return await fetch_privacy_monitoring(session)
