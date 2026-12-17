import secrets
from datetime import datetime, timedelta
from uuid import uuid4

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.storage import object_storage
from src.app.modules.audit.models.Dispute import Dispute
from src.app.modules.audit.models.QualityMetric import QualityMetric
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
from src.app.modules.monitoring.models.AccessLog import AccessLog
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)


FINAL_ASSIGNMENT_STATUSES = {
    TaskAssignmentStatus.ACCEPTED,
    TaskAssignmentStatus.REJECTED,
    TaskAssignmentStatus.EXPIRED,
}


async def anonymize_due_accounts(
    session: AsyncSession,
    redis_client,
    now: datetime,
) -> int:
    cutoff = now - timedelta(days=settings.ACCOUNT_ANONYMIZATION_DELAY_DAYS)
    result = await session.exec(
        select(User)
        .where(
            col(User.deletion_requested_at) <= cutoff,
            col(User.closure_confirmed).is_(False),
            col(User.is_anonymized).is_(False),
            col(User.is_superuser).is_(False),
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

        metric = await session.get(QualityMetric, user.id)
        if metric is not None:
            await session.delete(metric)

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
            session.add(assignment)

        await session.commit()
        anonymized_count += 1

    return anonymized_count


async def detach_finalized_assignments_for_anonymized_users(
    session: AsyncSession,
) -> int:
    users_result = await session.exec(
        select(User.id, User.history_id).where(col(User.is_anonymized).is_(True))
    )
    history_ids = dict(users_result.all())
    if not history_ids:
        return 0

    assignments_result = await session.exec(
        select(TaskAssignment).where(
            col(TaskAssignment.worker_id).in_(history_ids),
            col(TaskAssignment.status).in_(FINAL_ASSIGNMENT_STATUSES),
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
