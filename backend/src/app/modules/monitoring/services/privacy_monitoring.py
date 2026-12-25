from datetime import datetime, timedelta, timezone

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.monitoring.models.AccessLog import AccessLog
from src.app.modules.monitoring.models.Privacy import (
    FileAccessRead,
    PrivacyJobRun,
    PrivacyJobRunRead,
    PrivacyMonitoringRead,
)


async def fetch_privacy_monitoring(
    session: AsyncSession,
) -> PrivacyMonitoringRead:
    now = datetime.now(timezone.utc)
    account_cutoff = now - timedelta(days=settings.ACCOUNT_ANONYMIZATION_DELAY_DAYS)
    task_cutoff = now - timedelta(days=settings.TASK_RETENTION_DAYS)

    account_count_result = await session.exec(
        select(func.count())
        .select_from(User)
        .where(
            col(User.closure_confirmed).is_(False),
            col(User.deletion_requested_at) <= account_cutoff,
            col(User.is_anonymized).is_(False),
            col(User.is_superuser).is_(False),
        )
    )
    closure_count_result = await session.exec(
        select(func.count())
        .select_from(User)
        .where(
            col(User.closure_confirmed).is_(True),
            col(User.is_anonymized).is_(False),
            col(User.is_superuser).is_(False),
        )
    )
    campaign_count_result = await session.exec(
        select(func.count())
        .select_from(Campaign)
        .where(
            Campaign.status == CampaignStatus.FINISHED,
            col(Campaign.completed_at) <= task_cutoff,
        )
    )

    runs_result = await session.exec(
        select(PrivacyJobRun)
        .order_by(col(PrivacyJobRun.started_at).desc())
        .limit(30)
    )
    accesses_result = await session.exec(
        select(AccessLog, User.username)
        .join(User, User.id == AccessLog.user_id, isouter=True)
        .order_by(col(AccessLog.timestamp).desc())
        .limit(30)
    )

    return PrivacyMonitoringRead(
        task_retention_days=settings.TASK_RETENTION_DAYS,
        account_anonymization_delay_days=settings.ACCOUNT_ANONYMIZATION_DELAY_DAYS,
        pending_account_anonymizations=account_count_result.one(),
        pending_account_closures=closure_count_result.one(),
        pending_campaign_retention=campaign_count_result.one(),
        recent_runs=[
            PrivacyJobRunRead.model_validate(run, from_attributes=True)
            for run in runs_result.all()
        ],
        recent_file_accesses=[
            FileAccessRead(
                file_id=access.file_id,
                user_id=access.user_id,
                username=username,
                timestamp=access.timestamp,
            )
            for access, username in accesses_result.all()
        ],
    )
