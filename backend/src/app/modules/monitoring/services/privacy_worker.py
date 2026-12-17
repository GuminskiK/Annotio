import asyncio
from datetime import datetime, timedelta, timezone

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.deps.dbs import db_deps
from src.app.modules.campaigns.services.campaign_service import (
    advance_campaign_lifecycle,
)
from src.app.modules.monitoring.models.Privacy import PrivacyJobRun

from src.app.modules.monitoring.services.privacy_anonymization import (
    FINAL_ASSIGNMENT_STATUSES as FINAL_ASSIGNMENT_STATUSES,
    anonymize_due_accounts as anonymize_due_accounts,
    detach_finalized_assignments_for_anonymized_users as detach_finalized_assignments_for_anonymized_users,
)
from src.app.modules.monitoring.services.privacy_retention import (
    cleanup_storage_outbox as cleanup_storage_outbox,
    purge_due_campaign_tasks as purge_due_campaign_tasks,
)

logger = get_logger(__name__)


async def finish_fully_accepted_campaigns(session: AsyncSession, now: datetime) -> int:
    return await advance_campaign_lifecycle(session, now)


async def prune_privacy_job_history(session: AsyncSession, now: datetime) -> int:
    cutoff = now - timedelta(days=settings.PRIVACY_JOB_LOG_RETENTION_DAYS)
    result = await session.exec(
        select(PrivacyJobRun).where(PrivacyJobRun.started_at < cutoff)
    )
    runs = list(result.all())
    for run in runs:
        await session.delete(run)
    await session.commit()
    return len(runs)


async def _run_logged_job(job_name: str, operation) -> None:
    run = PrivacyJobRun(job_name=job_name, status="running")
    async with db_deps.AsyncSessionLocal() as session:
        session.add(run)
        await session.commit()
        await session.refresh(run)

    try:
        async with db_deps.AsyncSessionLocal() as session:
            now = datetime.now(timezone.utc)
            if job_name == "campaign_completion":
                processed_count = await finish_fully_accepted_campaigns(session, now)
            elif job_name == "confirmed_account_closure":
                from src.app.modules.monitoring.services.account_closure import (
                    close_confirmed_accounts,
                )

                processed_count = await close_confirmed_accounts(
                    session, db_deps.get_redis()
                )
            elif job_name == "account_anonymization":
                processed_count = await anonymize_due_accounts(
                    session,
                    db_deps.get_redis(),
                    now,
                )
                processed_count += (
                    await detach_finalized_assignments_for_anonymized_users(session)
                )
            else:
                processed_count = await operation(session, now)
        status = "completed"
        error_type = None
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.exception(
            "privacy_job_failed", job_name=job_name, error_type=type(error).__name__
        )
        status = "failed"
        processed_count = 0
        error_type = type(error).__name__

    async with db_deps.AsyncSessionLocal() as session:
        stored_run = await session.get(PrivacyJobRun, run.id)
        if stored_run is not None:
            stored_run.status = status
            stored_run.completed_at = datetime.now(timezone.utc)
            stored_run.processed_count = processed_count
            stored_run.error_type = error_type
            session.add(stored_run)
            await session.commit()


async def run_privacy_worker_once() -> None:
    from src.app.modules.finance.services.stripe_closure_worker import (
        process_stripe_closures,
    )

    await _run_logged_job("campaign_completion", finish_fully_accepted_campaigns)
    await _run_logged_job("confirmed_account_closure", None)
    await _run_logged_job("stripe_account_closure", process_stripe_closures)
    await _run_logged_job("account_anonymization", anonymize_due_accounts)
    await _run_logged_job("campaign_retention", purge_due_campaign_tasks)
    await _run_logged_job("storage_cleanup", cleanup_storage_outbox)
    await _run_logged_job("job_log_retention", prune_privacy_job_history)


async def privacy_worker() -> None:
    while True:
        try:
            await asyncio.sleep(settings.PRIVACY_WORKER_INTERVAL_SECONDS)
            await run_privacy_worker_once()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.exception(
                "privacy_worker_run_failed", error_type=type(error).__name__
            )
