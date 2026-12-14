import asyncio
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_deps
from src.app.modules.audit.models.Dispute import Dispute
from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.BackupCodes import BackupCode
from src.app.modules.auth.models.Users import User
from src.app.modules.auth.services.session_service import (
    deleteSession,
    getSessionsByUserId,
)
from src.app.modules.auth.utils.auth_utils import get_password_hash
from src.app.modules.auth.utils.email_crypto import encrypt_email
from src.app.modules.auth.utils.users_utils import get_blind_index
from src.app.modules.campaigns.models.CampaignAuditor import CampaignAuditor
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.campaigns.services.campaign_service import (
    advance_campaign_lifecycle,
)
from src.app.modules.monitoring.models.AccessLog import AccessLog
from src.app.modules.monitoring.models.Privacy import PrivacyJobRun
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task

logger = get_logger(__name__)

FINAL_ASSIGNMENT_STATUSES = {
    TaskAssignmentStatus.ACCEPTED,
    TaskAssignmentStatus.REJECTED,
    TaskAssignmentStatus.EXPIRED,
}
async def finish_fully_accepted_campaigns(session: AsyncSession, now: datetime) -> int:
    return await advance_campaign_lifecycle(session, now)


async def anonymize_due_accounts(
    session: AsyncSession,
    redis_client,
    now: datetime,
) -> int:
    cutoff = now - timedelta(days=settings.ACCOUNT_ANONYMIZATION_DELAY_DAYS)
    result = await session.exec(
        select(User)
        .where(
            User.deletion_requested_at <= cutoff,
            User.is_anonymized.is_(False),
            User.is_superuser.is_(False),
        )
        .with_for_update()
    )
    anonymized_count = 0
    for user in result.all():
        if user.avatar_url:
            await object_storage.delete(user.avatar_url)

        for session_id in await getSessionsByUserId(redis_client, user.id):
            await deleteSession(redis_client, session_id)

        key_result = await session.exec(select(APIKey).where(APIKey.user_id == user.id))
        for api_key in key_result.all():
            await redis_client.delete(f"apikey:{api_key.hashed_key}")
            await session.delete(api_key)

        backup_result = await session.exec(
            select(BackupCode).where(BackupCode.user_id == user.id)
        )
        for backup_code in backup_result.all():
            await session.delete(backup_code)

        user_tag = uuid4().hex
        anonymized_email = f"deleted_{user_tag}@anonymized.invalid"
        user.username = f"deleted_{user_tag}"
        user.email = encrypt_email(anonymized_email)
        user.email_blind_index = get_blind_index(anonymized_email)
        user.hashed_password = get_password_hash(secrets.token_urlsafe(64))
        user.roles = []
        user.is_activated = False
        user.is_blocked = True
        user.is_superuser = False
        user.totp_secret = None
        user.is_totp_enabled = False
        user.avatar_url = None
        user.is_anonymized = True
        user.anonymized_at = now
        session.add(user)

        access_result = await session.exec(
            select(AccessLog).where(AccessLog.user_id == user.id)
        )
        for access_log in access_result.all():
            access_log.user_id = None
            session.add(access_log)

        assignment_result = await session.exec(
            select(TaskAssignment).where(TaskAssignment.worker_id == user.id)
        )
        for assignment in assignment_result.all():
            dispute_result = await session.exec(
                select(Dispute).where(Dispute.assignment_id == assignment.id)
            )
            dispute = dispute_result.one_or_none()
            if dispute is not None:
                dispute.worker_reason = "[redacted]"
                session.add(dispute)

            assignment.worker_history_id = user.history_id
            assignment.draft_data_json = None
            assignment.draft_updated_at = None
            if assignment.status in FINAL_ASSIGNMENT_STATUSES:
                assignment.worker_id = None
                assignment.result_data_json = None
                session.add(assignment)

        await session.commit()
        user.email = anonymized_email
        anonymized_count += 1

    return anonymized_count


async def detach_finalized_assignments_for_anonymized_users(
    session: AsyncSession,
) -> int:
    users_result = await session.exec(
        select(User.id, User.history_id).where(User.is_anonymized.is_(True))
    )
    history_ids = dict(users_result.all())
    if not history_ids:
        return 0

    assignments_result = await session.exec(
        select(TaskAssignment).where(
            TaskAssignment.worker_id.in_(history_ids),
            TaskAssignment.status.in_(FINAL_ASSIGNMENT_STATUSES),
        )
    )
    detached_count = 0
    for assignment in assignments_result.all():
        worker_id = assignment.worker_id
        if worker_id is None:
            raise RuntimeError(
                f"Assignment {assignment.id} lost its worker before history detachment"
            )
        assignment.worker_history_id = history_ids[worker_id]
        assignment.worker_id = None
        assignment.result_data_json = None
        assignment.draft_data_json = None
        assignment.draft_updated_at = None
        session.add(assignment)
        dispute_result = await session.exec(
            select(Dispute).where(Dispute.assignment_id == assignment.id)
        )
        dispute = dispute_result.one_or_none()
        if dispute is not None:
            dispute.worker_reason = "[redacted]"
            session.add(dispute)
        detached_count += 1
    await session.commit()
    return detached_count


async def purge_due_campaign_tasks(session: AsyncSession, now: datetime) -> int:
    cutoff = now - timedelta(days=settings.TASK_RETENTION_DAYS)
    campaigns_result = await session.exec(
        select(Campaign).where(
            Campaign.status == CampaignStatus.FINISHED,
            Campaign.completed_at <= cutoff,
        )
    )
    purged_task_count = 0
    for campaign in campaigns_result.all():
        task_result = await session.exec(
            select(Task).where(Task.campaign_id == campaign.id)
        )
        tasks = list(task_result.all())
        task_ids = [task.id for task in tasks]
        assignments: list[TaskAssignment] = []
        if task_ids:
            assignments_result = await session.exec(
                select(TaskAssignment).where(TaskAssignment.task_id.in_(task_ids))
            )
            assignments = list(assignments_result.all())
        if any(
            assignment.status in OPEN_ASSIGNMENT_STATUSES
            for assignment in assignments
        ):
            logger.warning(
                "campaign_retention_skipped_open_assignments",
                campaign_id=str(campaign.id),
            )
            continue

        assignment_ids = [assignment.id for assignment in assignments]
        worker_ids = {
            assignment.worker_id
            for assignment in assignments
            if assignment.worker_id is not None
        }
        worker_history_ids: dict[UUID, UUID] = {}
        if worker_ids:
            worker_history_result = await session.exec(
                select(User.id, User.history_id).where(User.id.in_(worker_ids))
            )
            worker_history_ids = dict(worker_history_result.all())
        related_file_ids = []
        resource_result = await session.exec(
            select(ResourceFile).where(ResourceFile.task_id.in_(task_ids))
        ) if task_ids else None
        resources = list(resource_result.all()) if resource_result is not None else []
        response_files: list[AssignmentResponseFile] = []
        if assignment_ids:
            response_files_result = await session.exec(
                select(AssignmentResponseFile).where(
                    AssignmentResponseFile.assignment_id.in_(assignment_ids)
                )
            )
            response_files = list(response_files_result.all())
        related_file_ids.extend(resource.id for resource in resources)
        related_file_ids.extend(response_file.id for response_file in response_files)
        if related_file_ids:
            access_logs_result = await session.exec(
                select(AccessLog).where(AccessLog.file_id.in_(related_file_ids))
            )
            for access_log in access_logs_result.all():
                await session.delete(access_log)

        uploads_filters = []
        if task_ids:
            uploads_filters.append(FileUploadSession.task_id.in_(task_ids))
        if assignment_ids:
            uploads_filters.append(
                FileUploadSession.assignment_id.in_(assignment_ids)
            )
        if uploads_filters:
            from sqlalchemy import or_

            uploads_result = await session.exec(
                select(FileUploadSession).where(or_(*uploads_filters))
            )
            for upload in uploads_result.all():
                if upload.status == "pending":
                    await object_storage.abort_multipart_upload(
                        upload.storage_path,
                        upload.multipart_upload_id,
                    )
                await session.delete(upload)

        for response_file in response_files:
            await object_storage.delete(response_file.storage_path)
            await session.delete(response_file)

        from src.app.modules.tasks.services.task_crud import (
            delete_resource_file_preserving_shared_storage,
        )

        for resource in resources:
            await delete_resource_file_preserving_shared_storage(session, resource)

        for assignment in assignments:
            if assignment.worker_history_id is None and assignment.worker_id is not None:
                assignment.worker_history_id = worker_history_ids[
                    assignment.worker_id
                ]
            assignment.worker_id = None
            assignment.task_id = None
            assignment.task_title = "Task removed"
            assignment.result_data_json = None
            assignment.draft_data_json = None
            assignment.draft_updated_at = None
            session.add(assignment)

            dispute_result = await session.exec(
                select(Dispute).where(Dispute.assignment_id == assignment.id)
            )
            dispute = dispute_result.one_or_none()
            if dispute is not None:
                await session.delete(dispute)

        auditor_result = await session.exec(
            select(CampaignAuditor).where(
                CampaignAuditor.campaign_id == campaign.id
            )
        )
        for auditor_assignment in auditor_result.all():
            await session.delete(auditor_assignment)

        for task in tasks:
            await session.delete(task)
            purged_task_count += 1
        await session.flush()
        await session.delete(campaign)
        await session.commit()
    return purged_task_count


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
            elif job_name == "account_anonymization":
                processed_count = await anonymize_due_accounts(
                    session,
                    db_deps.get_redis(),
                    now,
                )
                processed_count += await detach_finalized_assignments_for_anonymized_users(session)
            else:
                processed_count = await operation(session, now)
        status = "completed"
        error_type = None
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.exception("privacy_job_failed", job_name=job_name, error_type=type(error).__name__)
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
    await _run_logged_job("campaign_completion", finish_fully_accepted_campaigns)
    await _run_logged_job("account_anonymization", anonymize_due_accounts)
    await _run_logged_job("campaign_retention", purge_due_campaign_tasks)
    await _run_logged_job("job_log_retention", prune_privacy_job_history)


async def privacy_worker() -> None:
    while True:
        try:
            await asyncio.sleep(settings.PRIVACY_WORKER_INTERVAL_SECONDS)
            await run_privacy_worker_once()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.exception("privacy_worker_run_failed", error_type=type(error).__name__)
