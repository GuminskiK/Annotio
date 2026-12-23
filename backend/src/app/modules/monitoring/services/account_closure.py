from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from botocore.exceptions import ClientError
from sqlalchemy import delete, update
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.logger import get_logger
from src.app.core.config import settings
from src.app.core.encryption import decode_key, encrypt_text
from src.app.core.storage import object_storage
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.audit.models.AuditEntry import AuditEntry
from src.app.modules.audit.models.Dispute import Dispute
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.auth.models.BackupCodes import BackupCode
from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.CampaignAuditor import CampaignAuditor
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.campaigns.services.campaign_service import release_assignment_reserve_if_campaign_stopped
from src.app.modules.finance.models.PaymentOperation import PaymentOperation, PaymentOperationStatus
from src.app.modules.finance.models.PendingStripeAccountClosure import PendingStripeAccountClosure
from src.app.modules.finance.models.Transaction import Transaction
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.services.system_wallet import transfer_wallet_to_system
from src.app.modules.monitoring.models.AccessLog import AccessLog
from src.app.modules.monitoring.models.StorageCleanup import StorageCleanup
from src.app.modules.monitoring.services.privacy_anonymization import (
    pseudonymize_account,
)
from src.app.modules.notifications.models.Notifications import Notification
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.ExportJob import ExportJob
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment, TaskAssignmentStatus
from src.app.modules.tasks.models.Tasks import Task

logger = get_logger(__name__)


async def notify_admins_account_closure_failure(
    session: AsyncSession,
    user_id: UUID,
    error_type: str,
) -> None:
    message = f"Account closure for {user_id} failed: {error_type}. Review it in Privacy monitoring."
    admin_result = await session.exec(
        select(User.id).where(col(User.is_superuser).is_(True))
    )
    admin_ids = list(admin_result.all())
    if not admin_ids:
        logger.error("account_closure_alert_has_no_administrator", user_id=str(user_id))
        return

    existing_result = await session.exec(
        select(Notification.recipient_user_id).where(
            col(Notification.recipient_user_id).in_(admin_ids),
            Notification.message == message,
        )
    )
    existing_admin_ids = set(existing_result.all())

    session.add_all([
        Notification(recipient_user_id=admin_id, message=message)
        for admin_id in admin_ids
        if admin_id not in existing_admin_ids
    ])
    await session.commit()


async def delete_unpublished_campaigns(
    session: AsyncSession, campaigns: list[Campaign]
) -> list[Campaign]:
    retained = []
    for campaign in campaigns:
        if campaign.status != CampaignStatus.DRAFT:
            retained.append(campaign)
            continue
        if campaign.locked_budget != 0:
            raise RuntimeError("An unpublished campaign has locked funds")
        tasks_result = await session.exec(
            select(Task).where(Task.campaign_id == campaign.id).with_for_update()
        )
        tasks = list(tasks_result.all())
        task_ids = [task.id for task in tasks]
        if task_ids:
            assignments_result = await session.exec(
                select(TaskAssignment.id).where(col(TaskAssignment.task_id).in_(task_ids)).limit(1)
            )
            if assignments_result.first() is not None:
                raise RuntimeError("An unpublished campaign has assignments")
            resources_result = await session.exec(
                select(ResourceFile).where(col(ResourceFile.task_id).in_(task_ids))
            )
            for resource in resources_result.all():
                storage_path = resource.storage_path
                await session.exec(delete(AccessLog).where(col(AccessLog.file_id) == resource.id))
                await session.delete(resource)
                await session.flush()
                references = await session.exec(
                    select(func.count()).select_from(ResourceFile).where(
                        ResourceFile.storage_path == storage_path
                    )
                )
                if references.one() == 0 and await session.get(StorageCleanup, storage_path) is None:
                    session.add(StorageCleanup(storage_path=storage_path))
            for task in tasks:
                await session.delete(task)
        await session.exec(
            delete(CampaignAuditor).where(col(CampaignAuditor.campaign_id) == campaign.id)
        )
        await session.flush()
        await session.delete(campaign)
    await session.flush()
    return retained


async def close_confirmed_account(session: AsyncSession, redis_client, user_id: UUID) -> bool:
    result = await session.exec(
        select(User).where(User.id == user_id).with_for_update()
    )
    user = result.one_or_none()
    if user is None or not user.closure_confirmed:
        return False
    if user.id == SYSTEM_USER_ID or user.is_superuser:
        raise RuntimeError("System and administrator accounts cannot be closed")
    if not user.is_anonymized:
        await pseudonymize_account(
            session,
            redis_client,
            user,
            datetime.now(timezone.utc),
        )
        await session.commit()

    pending = await session.exec(
        select(PaymentOperation.id)
        .where(
            PaymentOperation.user_id == user_id,
            PaymentOperation.status == PaymentOperationStatus.PENDING,
        )
        .with_for_update()
    )
    if pending.first() is not None:
        logger.info("account_closure_waiting_for_payments", user_id=str(user_id))
        await session.rollback()
        return False

    jobs_result = await session.exec(
        select(ExportJob).where(ExportJob.user_id == user_id).with_for_update()
    )
    jobs = list(jobs_result.all())
    if any(job.status == "PROCESSING" for job in jobs):
        logger.info("account_closure_waiting_for_export", user_id=str(user_id))
        await session.rollback()
        return False

    campaigns_result = await session.exec(
        select(Campaign).where(Campaign.requester_id == user_id).with_for_update()
    )
    campaigns = list(campaigns_result.all())
    wallet_result = await session.exec(
        select(Wallet).where(Wallet.user_id == user_id).with_for_update()
    )
    wallet = wallet_result.one_or_none()
    if wallet is None:
        raise RuntimeError("The closing account has no wallet")
    campaign_locked = sum((Decimal(campaign.locked_budget) for campaign in campaigns), Decimal(0))
    if Decimal(wallet.locked_balance) != campaign_locked:
        raise RuntimeError("The closing account has unreconciled locked funds")

    assignments_result = await session.exec(
        select(TaskAssignment).where(TaskAssignment.worker_id == user_id).with_for_update()
    )
    assignments = list(assignments_result.all())
    assignment_ids = [assignment.id for assignment in assignments]
    reserved_ids = [
        assignment.id
        for assignment in assignments
        if assignment.status == TaskAssignmentStatus.RESERVED
    ]
    uploads_result = await session.exec(
        select(FileUploadSession).where(FileUploadSession.user_id == user_id).with_for_update()
    )
    for upload in uploads_result.all():
        if upload.status == "pending":
            try:
                await object_storage.abort_multipart_upload(upload.storage_path, upload.multipart_upload_id)
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") != "NoSuchUpload":
                    raise
                await object_storage.delete(upload.storage_path)
        await session.delete(upload)
    if reserved_ids:
        files_result = await session.exec(
            select(AssignmentResponseFile).where(col(AssignmentResponseFile.assignment_id).in_(reserved_ids))
        )
        for file in files_result.all():
            await object_storage.delete(file.storage_path)
            await session.exec(delete(AccessLog).where(col(AccessLog.file_id) == file.id))
            await session.delete(file)
    for job in jobs:
        if job.storage_path:
            await object_storage.delete(job.storage_path)
        await session.delete(job)
    await session.flush()
    campaigns = await delete_unpublished_campaigns(session, campaigns)
    transfer = await transfer_wallet_to_system(session, user_id)
    now = datetime.now(timezone.utc)
    for campaign in campaigns:
        campaign.requester_id = SYSTEM_USER_ID
        campaign.title = "Closed account campaign"
        campaign.description = "Campaign retained after account closure."
        if campaign.status != CampaignStatus.FINISHED:
            campaign.status = CampaignStatus.PAUSED
            campaign.pause_requested_at = now
            campaign.paused_at = now
        session.add(campaign)
    await session.exec(
        update(Task).where(col(Task.owner_id) == user_id).values(owner_id=SYSTEM_USER_ID)
    )
    await session.flush()
    for assignment in assignments:
        if assignment.status == TaskAssignmentStatus.RESERVED:
            assignment.status = TaskAssignmentStatus.EXPIRED
            await release_assignment_reserve_if_campaign_stopped(
                session, assignment, TaskAssignmentStatus.RESERVED
            )
        assignment.worker_id = None
        assignment.worker_history_id = None
        assignment.platform_payout = assignment.status in {
            TaskAssignmentStatus.SUBMITTED,
            TaskAssignmentStatus.REJECTED_PENDING,
            TaskAssignmentStatus.DISPUTED,
        }
        assignment.draft_data_json = None
        assignment.draft_updated_at = None
        session.add(assignment)

    await session.exec(delete(CampaignAuditor).where(col(CampaignAuditor.auditor_id) == user_id))
    await session.exec(
        update(AuditEntry).where(col(AuditEntry.auditor_id) == user_id).values(
            auditor_id=SYSTEM_USER_ID, reason="[redacted]"
        )
    )
    if assignment_ids:
        await session.exec(
            update(Dispute).where(col(Dispute.assignment_id).in_(assignment_ids)).values(
                worker_reason="[redacted]"
            )
        )
    await session.exec(update(AccessLog).where(col(AccessLog.user_id) == user_id).values(user_id=None))
    await session.exec(delete(Notification).where(col(Notification.recipient_user_id) == user_id))
    await session.exec(update(Notification).where(col(Notification.sender_user_id) == user_id).values(sender_user_id=None))
    await session.exec(delete(BackupCode).where(col(BackupCode.user_id) == user_id))
    await session.exec(delete(QualityMetric).where(col(QualityMetric.user_id) == user_id))
    await session.exec(delete(Transaction).where(col(Transaction.wallet_id) == user_id))
    await session.exec(delete(PaymentOperation).where(col(PaymentOperation.user_id) == user_id))
    if user.stripe_account_id:
        session.add(
            PendingStripeAccountClosure(
                encrypted_account_id=encrypt_text(
                    user.stripe_account_id,
                    decode_key(settings.EMAIL_ENCRYPTION_KEY),
                    b"annotio:stripe-account-closure:v1",
                )
            )
        )
    transfer.source_user_id = None
    session.add(transfer)
    await session.flush()
    await session.exec(delete(Wallet).where(col(Wallet.user_id) == user_id))
    await session.exec(delete(User).where(col(User.id) == user_id))
    await session.commit()
    logger.info("account_closure_completed", transfer_id=str(transfer.id))
    return True


async def close_confirmed_accounts(session: AsyncSession, redis_client) -> int:
    result = await session.exec(
        select(User.id).where(col(User.closure_confirmed).is_(True), col(User.is_superuser).is_(False))
    )
    user_ids = list(result.all())
    closed = 0
    failed = 0
    for user_id in user_ids:
        try:
            if await close_confirmed_account(session, redis_client, user_id):
                closed += 1
        except Exception as error:
            await session.rollback()
            logger.exception("account_closure_failed", user_id=str(user_id))
            await notify_admins_account_closure_failure(
                session,
                user_id,
                type(error).__name__,
            )
            failed += 1
    if failed:
        raise RuntimeError(f"{failed} account closures failed")
    return closed
