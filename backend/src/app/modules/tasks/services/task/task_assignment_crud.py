from datetime import timedelta, timezone
from uuid import UUID

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import TaskAssignmentNotFoundException
from src.app.core.logger import get_logger
from src.app.modules.audit.models.AuditEntry import AuditEntry, DecisionType
from src.app.modules.audit.models.Dispute import Dispute, DisputeStatus
from src.app.modules.auth.models.Users import Role
from src.app.modules.campaigns.models.CampaignAuditor import CampaignAuditor
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.tasks.models.TaskAssignments import (
    AdminDisputeQueueItem,
    AssignmentHistoryRead,
    AssignmentStats,
    AuditorReviewQueueItem,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task

logger = get_logger(__name__)


def _admin_dispute_query():
    return (
        select(Dispute, TaskAssignment, Task, Campaign)
        .join(TaskAssignment, col(TaskAssignment.id) == col(Dispute.assignment_id))
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(
            Dispute.status == DisputeStatus.OPEN,
            TaskAssignment.status == TaskAssignmentStatus.DISPUTED,
        )
    )


def _admin_dispute_queue_item(
    row: tuple[Dispute, TaskAssignment, Task, Campaign],
    rejection_reason: str | None,
) -> AdminDisputeQueueItem:
    _, assignment, task, campaign = row
    return AdminDisputeQueueItem(
        assignment_id=assignment.id,
        task_id=task.id,
        task_title=(
            assignment.task_title
            or str(task.data_json.get("instruction") or "Task bez tytułu")
        ),
        campaign_title=campaign.title,
        submitted_at=assignment.submitted_at,
        rejection_reason=rejection_reason,
        worker_reason=row[0].worker_reason,
    )


async def fetch_admin_dispute_queue(
    session: AsyncSession,
) -> list[AdminDisputeQueueItem]:
    result = await session.exec(
        _admin_dispute_query().order_by(col(TaskAssignment.reserved_at).asc())
    )
    rows = result.all()
    assignment_ids = [row[1].id for row in rows]
    if not assignment_ids:
        return []
    reasons_result = await session.exec(
        select(AuditEntry.assignment_id, AuditEntry.reason).where(
            col(AuditEntry.assignment_id).in_(assignment_ids),
            AuditEntry.decision == DecisionType.REJECT,
        )
    )
    rejection_reasons = {
        assignment_id: reason for assignment_id, reason in reasons_result.all()
    }
    return [
        _admin_dispute_queue_item(row, rejection_reasons.get(row[1].id))
        for row in rows
    ]


async def fetch_admin_dispute(
    session: AsyncSession,
    assignment_id: UUID,
) -> AdminDisputeQueueItem:
    result = await session.exec(
        _admin_dispute_query().where(TaskAssignment.id == assignment_id)
    )
    row = result.one_or_none()
    if row is None:
        raise TaskAssignmentNotFoundException()
    reason_result = await session.exec(
        select(AuditEntry.reason).where(
            AuditEntry.assignment_id == assignment_id,
            AuditEntry.decision == DecisionType.REJECT,
        )
    )
    return _admin_dispute_queue_item(row, reason_result.first())


async def fetch_task_assignment_by_id(session: AsyncSession, task_assignment_id: UUID):

    result = await session.exec(select(TaskAssignment).where(TaskAssignment.id == task_assignment_id))
    task_assignment = result.one_or_none()

    if not task_assignment:
        logger.warning("task_assignment_fetch_failed", assignment_id=str(task_assignment_id))
        raise TaskAssignmentNotFoundException()

    return task_assignment


async def fetch_user_task_assignments(session: AsyncSession, worker_id: UUID):

    result = await session.exec(select(TaskAssignment).where(TaskAssignment.worker_id == worker_id))
    return result.all()


async def fetch_my_assignment_history(
    session: AsyncSession,
    worker_id: UUID,
) -> list[AssignmentHistoryRead]:
    result = await session.exec(
        select(TaskAssignment, Dispute, Task, AuditEntry)
        .outerjoin(
            Dispute,
            col(Dispute.assignment_id) == col(TaskAssignment.id),
        )
        .outerjoin(Task, col(Task.id) == col(TaskAssignment.task_id))
        .outerjoin(
            AuditEntry,
            (col(AuditEntry.assignment_id) == col(TaskAssignment.id))
            & (AuditEntry.decision == DecisionType.REJECT),
        )
        .where(TaskAssignment.worker_id == worker_id)
        .order_by(col(TaskAssignment.reserved_at).desc())
    )
    return [
        AssignmentHistoryRead(
            id=assignment.id,
            task_id=assignment.task_id,
            task_title=(
                assignment.task_title
                or (str(task.data_json.get("instruction")) if task is not None else None)
                or "Task bez tytułu"
            ),
            status=assignment.status,
            expires_at=assignment.expires_at,
            reserved_at=assignment.reserved_at,
            submitted_at=assignment.submitted_at,
            rejected_at=assignment.rejected_at,
            dispute_id=dispute.id if dispute else None,
            dispute_status=dispute.status.value if dispute else None,
            dispute_reason=dispute.worker_reason if dispute else None,
            rejection_reason=audit_entry.reason if audit_entry else None,
        )
        for assignment, dispute, task, audit_entry in result.all()
    ]


async def fetch_my_assignment_stats(
    session: AsyncSession,
    worker_id: UUID,
) -> AssignmentStats:
    assignments = await fetch_user_task_assignments(session, worker_id)
    active_statuses = {
        TaskAssignmentStatus.RESERVED,
        TaskAssignmentStatus.SUBMITTED,
        TaskAssignmentStatus.REJECTED_PENDING,
        TaskAssignmentStatus.DISPUTED,
    }
    return AssignmentStats(
        total=len(assignments),
        active=sum(assignment.status in active_statuses for assignment in assignments),
        completed=sum(assignment.status == TaskAssignmentStatus.ACCEPTED for assignment in assignments),
        disputed=sum(assignment.status == TaskAssignmentStatus.DISPUTED for assignment in assignments),
        rejected=sum(assignment.status == TaskAssignmentStatus.REJECTED for assignment in assignments),
        expired=sum(assignment.status == TaskAssignmentStatus.EXPIRED for assignment in assignments),
    )


async def fetch_auditor_review_queue(
    session: AsyncSession,
    auditor_id: UUID,
) -> list[AuditorReviewQueueItem]:
    result = await session.exec(
        select(
            TaskAssignment,
            Task,
            Campaign,
        )
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .join(
            CampaignAuditor,
            (col(CampaignAuditor.campaign_id) == col(Campaign.id))
            & (col(CampaignAuditor.auditor_id) == auditor_id),
        )
        .where(TaskAssignment.status == TaskAssignmentStatus.SUBMITTED)
        .order_by(col(TaskAssignment.submitted_at).asc())
    )
    items = []
    for assignment, task, campaign in result.all():
        submitted_at = assignment.submitted_at
        if submitted_at is not None and submitted_at.tzinfo is None:
            submitted_at = submitted_at.replace(tzinfo=timezone.utc)
        items.append(
            AuditorReviewQueueItem(
                assignment_id=assignment.id,
                task_id=task.id,
                campaign_id=campaign.id,
                campaign_title=campaign.title,
                instruction=str(task.data_json.get("instruction", "")),
                submitted_at=submitted_at,
                auto_accept_at=(
                    submitted_at + timedelta(hours=campaign.auto_accept_delay_hours)
                    if submitted_at is not None
                    else None
                ),
            )
        )
    return items


async def can_review_assignment(
    session: AsyncSession,
    assignment: TaskAssignment,
    user_id: UUID,
    roles: list[Role],
    is_superuser: bool,
) -> bool:
    if is_superuser:
        return True

    campaign_result = await session.exec(
        select(Campaign.id, Campaign.requester_id)
        .join(Task, col(Task.campaign_id) == col(Campaign.id))
        .where(Task.id == assignment.task_id)
    )
    campaign = campaign_result.one_or_none()
    if campaign is None:
        return False
    campaign_id, requester_id = campaign
    if requester_id == user_id:
        return True
    if Role.AUDITOR not in roles:
        return False

    member_result = await session.exec(
        select(CampaignAuditor.id).where(
            CampaignAuditor.campaign_id == campaign_id,
            CampaignAuditor.auditor_id == user_id,
        )
    )
    return member_result.one_or_none() is not None