from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlmodel import select
from src.app.core.exceptions import BadRequestException, TaskNotFoundException
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.audit.models.Dispute import Dispute, DisputeStatus
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.audit.services.quality_metric_service import (
    block_users_if_rejection_rate_too_high,
    update_quality_metric,
)
from src.app.modules.audit.services.quality_worker import (
    auto_accept_submissions,
    expire_reserved_assignments,
    finalize_rejected_assignments,
    resolve_system_disputes,
)
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignStatus,
)
from src.app.modules.finance.models.Transaction import Transaction, TransactionType
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.services.system_wallet import get_system_wallet
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task
from backend.src.app.modules.tasks.services.task.task_assignment_change_status import (
    accept_task_assignment,
    auditor_won_dispute,
    dispute_rejection,
)
from backend.src.app.modules.tasks.services.task.task_assignment_service import reserve_task


async def create_active_task(
    db_session,
    requester: User,
    *,
    required_assignments: int = 1,
    auto_accept_delay_hours: int = 48,
) -> tuple[Campaign, Task]:
    campaign = Campaign(
        id=uuid4(),
        requester_id=requester.id,
        title="Quality test campaign",
        description="Quality worker test",
        auto_accept_delay_hours=auto_accept_delay_hours,
        status=CampaignStatus.ACTIVE,
        locked_budget=Decimal("10.00"),
    )
    db_session.add(campaign)

    task = Task(
        id=uuid4(),
        campaign_id=campaign.id,
        owner_id=requester.id,
        data_json={"instruction": "Answer this task"},
        reward=Decimal("2.50"),
        required_assignments=required_assignments,
        time_limit_minutes=30,
    )
    db_session.add(task)

    requester_wallet = await db_session.get(Wallet, requester.id)
    assert requester_wallet is not None
    requester_wallet.locked_balance = Decimal("10.00")
    requester_wallet.available_balance = Decimal("10.00")
    db_session.add(requester_wallet)
    await db_session.commit()
    return campaign, task


@pytest.mark.asyncio
async def test_system_requester_dispute_pays_worker_and_finishes_campaign(
    db_session, requester_user, user
):
    system_wallet = await get_system_wallet(db_session)
    system_wallet.locked_balance = Decimal("2.50")
    campaign, task = await create_active_task(db_session, requester_user)
    campaign.requester_id = SYSTEM_USER_ID
    campaign.status = CampaignStatus.PAUSED
    campaign.locked_budget = Decimal("2.50")
    task.owner_id = SYSTEM_USER_ID
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.DISPUTED,
        result_data_json={"answer": "preserved"},
    )
    dispute = Dispute(assignment_id=assignment.id, worker_reason="Reason")
    db_session.add_all([system_wallet, campaign, task, assignment, dispute])
    await db_session.commit()

    await resolve_system_disputes(db_session)
    await db_session.refresh(assignment)
    await db_session.refresh(dispute)
    await db_session.refresh(system_wallet)
    worker_wallet = await db_session.get(Wallet, user.id)
    await db_session.refresh(worker_wallet)
    assert assignment.status == TaskAssignmentStatus.ACCEPTED
    assert assignment.result_data_json == {"answer": "preserved"}
    assert dispute.status == DisputeStatus.RESOLVED_ACCEPTED
    assert worker_wallet.available_balance == Decimal("2.50")
    assert system_wallet.locked_balance == Decimal("0")

    from src.app.modules.campaigns.services.campaign_service import advance_campaign_lifecycle

    assert await advance_campaign_lifecycle(db_session, datetime.now(timezone.utc)) == 1
    await db_session.refresh(campaign)
    assert campaign.status == CampaignStatus.FINISHED
    await resolve_system_disputes(db_session)
    await db_session.refresh(worker_wallet)
    assert worker_wallet.available_balance == Decimal("2.50")


@pytest.mark.asyncio
async def test_system_worker_dispute_is_resolved_for_requester(db_session, requester_user):
    await get_system_wallet(db_session)
    campaign, task = await create_active_task(db_session, requester_user)
    campaign.status = CampaignStatus.PAUSED
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=None,
        platform_payout=True,
        status=TaskAssignmentStatus.DISPUTED,
        result_data_json={"answer": "preserved"},
    )
    dispute = Dispute(assignment_id=assignment.id, worker_reason="Reason")
    db_session.add_all([campaign, assignment, dispute])
    await db_session.commit()

    await resolve_system_disputes(db_session)
    await db_session.refresh(assignment)
    await db_session.refresh(dispute)
    assert assignment.status == TaskAssignmentStatus.REJECTED
    assert assignment.result_data_json == {"answer": "preserved"}
    assert dispute.status == DisputeStatus.RESOLVED_REJECTED


@pytest.mark.asyncio
async def test_dispute_with_both_system_parties_accepts_answer(db_session, requester_user):
    system_wallet = await get_system_wallet(db_session)
    system_wallet.locked_balance = Decimal("2.50")
    campaign, task = await create_active_task(db_session, requester_user)
    campaign.requester_id = SYSTEM_USER_ID
    campaign.status = CampaignStatus.PAUSED
    campaign.locked_budget = Decimal("2.50")
    task.owner_id = SYSTEM_USER_ID
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=None,
        platform_payout=True,
        status=TaskAssignmentStatus.DISPUTED,
        result_data_json={"answer": "preserved"},
    )
    dispute = Dispute(assignment_id=assignment.id, worker_reason="Reason")
    db_session.add_all([system_wallet, campaign, task, assignment, dispute])
    await db_session.commit()
    await resolve_system_disputes(db_session)
    await db_session.refresh(assignment)
    await db_session.refresh(dispute)
    await db_session.refresh(system_wallet)
    assert assignment.status == TaskAssignmentStatus.ACCEPTED
    assert dispute.status == DisputeStatus.RESOLVED_ACCEPTED
    assert system_wallet.available_balance == Decimal("2.50")
    assert system_wallet.locked_balance == 0


@pytest.mark.asyncio
async def test_expired_assignment_is_reusable(
    db_session,
    requester_user,
    user,
):
    _, task = await create_active_task(db_session, requester_user)
    expired = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.RESERVED,
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    db_session.add(expired)
    await db_session.commit()

    await expire_reserved_assignments(db_session, datetime.now(timezone.utc))

    await db_session.refresh(expired)
    assert expired.status == TaskAssignmentStatus.EXPIRED

    replacement = await reserve_task(db_session, task.id, user.id)
    assert replacement.id != expired.id
    assert replacement.status == TaskAssignmentStatus.RESERVED


@pytest.mark.asyncio
async def test_rejected_assignment_frees_slot_but_counts_toward_worker_limit(
    db_session,
    requester_user,
    user,
):
    _, task = await create_active_task(db_session, requester_user)
    rejected = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.REJECTED_PENDING,
        rejected_at=datetime.now(timezone.utc) - timedelta(hours=49),
    )
    db_session.add(rejected)
    await db_session.commit()

    await finalize_rejected_assignments(db_session, datetime.now(timezone.utc))
    await db_session.refresh(rejected)
    assert rejected.status == TaskAssignmentStatus.REJECTED

    with pytest.raises(BadRequestException, match="execution limit"):
        await reserve_task(db_session, task.id, user.id)

    requester_user.roles = [Role.WORKER]
    db_session.add(requester_user)
    await db_session.commit()
    replacement = await reserve_task(db_session, task.id, requester_user.id)
    assert replacement.status == TaskAssignmentStatus.RESERVED


@pytest.mark.asyncio
async def test_dispute_has_reason_and_resolves_as_rejected(
    db_session,
    requester_user,
    user,
):
    _, task = await create_active_task(db_session, requester_user)
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.REJECTED_PENDING,
        rejected_at=datetime.now(timezone.utc),
    )
    db_session.add(assignment)
    await db_session.commit()

    disputed = await dispute_rejection(
        db_session,
        assignment.id,
        "Odpowiedz powinna zostać zaakceptowana.",
    )
    assert disputed.status == TaskAssignmentStatus.DISPUTED

    dispute_result = await db_session.exec(
        select(Dispute).where(Dispute.assignment_id == assignment.id)
    )
    dispute = dispute_result.one()
    assert dispute.status == DisputeStatus.OPEN
    assert dispute.worker_reason == "Odpowiedz powinna zostać zaakceptowana."

    resolved = await auditor_won_dispute(db_session, assignment.id)
    assert resolved.status == TaskAssignmentStatus.REJECTED

    await db_session.refresh(dispute)
    assert dispute.status == DisputeStatus.RESOLVED_REJECTED

    metric = await db_session.get(QualityMetric, user.id)
    assert metric is not None
    assert metric.total_tasks == 1
    assert metric.rejected_tasks == 1
    assert metric.rejection_rate == 1.0


@pytest.mark.asyncio
async def test_accept_updates_once_and_blocks_duplicate_accept(
    db_session,
    requester_user,
    user,
):
    _, task = await create_active_task(db_session, requester_user)
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        submitted_at=datetime.now(timezone.utc),
    )
    db_session.add(assignment)
    await db_session.commit()

    accepted = await accept_task_assignment(db_session, assignment.id)
    assert accepted.status == TaskAssignmentStatus.ACCEPTED

    metric = await db_session.get(QualityMetric, user.id)
    assert metric is not None
    assert metric.total_tasks == 1
    assert metric.rejected_tasks == 0
    await db_session.refresh(assignment)
    assert assignment.quality_processed_at is not None

    payout_result = await db_session.exec(
        select(Transaction).where(
            Transaction.reference_id == assignment.id,
            Transaction.type == TransactionType.PAYOUT,
        )
    )
    assert len(payout_result.all()) == 1

    with pytest.raises(TaskNotFoundException):
        await accept_task_assignment(db_session, assignment.id)

    await db_session.refresh(metric)
    assert metric.total_tasks == 1


@pytest.mark.asyncio
async def test_auto_accept_after_configured_delay(
    db_session,
    requester_user,
    user,
):
    _, task = await create_active_task(db_session, requester_user)
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        submitted_at=datetime.now(timezone.utc) - timedelta(hours=49),
    )
    db_session.add(assignment)
    await db_session.commit()

    await auto_accept_submissions(db_session, datetime.now(timezone.utc))
    await db_session.refresh(assignment)

    assert assignment.status == TaskAssignmentStatus.ACCEPTED

    metric = await db_session.get(QualityMetric, user.id)
    assert metric is not None
    assert metric.total_tasks == 1
    assert metric.rejected_tasks == 0

    payout_result = await db_session.exec(
        select(Transaction).where(
            Transaction.reference_id == assignment.id,
            Transaction.type == TransactionType.PAYOUT,
        )
    )
    assert len(payout_result.all()) == 1


@pytest.mark.asyncio
async def test_auto_accept_waits_for_campaign_delay_and_accepts_at_zero(
    db_session,
    requester_user,
    user,
):
    campaign, task = await create_active_task(
        db_session,
        requester_user,
        auto_accept_delay_hours=6,
    )
    now = datetime.now(timezone.utc)
    waits = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        submitted_at=now - timedelta(hours=5),
    )
    immediate = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        submitted_at=now,
    )
    missing_submission_time = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        submitted_at=None,
        reserved_at=now - timedelta(hours=7),
    )
    db_session.add_all([waits, immediate, missing_submission_time])
    await db_session.commit()

    await auto_accept_submissions(db_session, now)

    await db_session.refresh(waits)
    await db_session.refresh(immediate)
    await db_session.refresh(missing_submission_time)
    assert waits.status == TaskAssignmentStatus.SUBMITTED
    assert immediate.status == TaskAssignmentStatus.SUBMITTED
    assert missing_submission_time.status == TaskAssignmentStatus.SUBMITTED

    campaign.auto_accept_delay_hours = 0
    db_session.add(campaign)
    await db_session.commit()
    await auto_accept_submissions(db_session, now)

    await db_session.refresh(waits)
    await db_session.refresh(immediate)
    assert waits.status == TaskAssignmentStatus.ACCEPTED
    assert immediate.status == TaskAssignmentStatus.ACCEPTED


@pytest.mark.asyncio
async def test_quality_metric_blocks_after_minimum_and_threshold(
    db_session,
    user,
    monkeypatch,
):
    monkeypatch.setattr("src.app.core.config.settings.MIN_RANKING_TASK_NUMBER", 2)
    monkeypatch.setattr("src.app.core.config.settings.MAX_REJECTION_RATE", 0.5)

    await update_quality_metric(
        db_session,
        user.id,
        TaskAssignmentStatus.ACCEPTED,
    )
    await update_quality_metric(
        db_session,
        user.id,
        TaskAssignmentStatus.REJECTED,
    )
    await db_session.commit()

    await block_users_if_rejection_rate_too_high(db_session)

    await db_session.refresh(user)
    metric = await db_session.get(QualityMetric, user.id)
    assert metric is not None
    assert metric.total_tasks == 2
    assert metric.rejected_tasks == 1
    assert metric.rejection_rate == 0.5
    assert metric.blocked is True
    assert user.is_blocked is True


@pytest.mark.asyncio
async def test_admin_ranking_includes_user_search_fields(
    client,
    user,
    override_admin,
    db_session,
):
    metric = QualityMetric(
        user_id=user.id,
        rejection_rate=0.2,
        rejected_tasks=2,
        total_tasks=10,
    )
    db_session.add(metric)
    await db_session.commit()

    response = client.get("/ranking")

    assert response.status_code == 200
    assert response.json() == [
        {
            "user_id": str(user.id),
            "username": user.username,
            "rejection_rate": 0.2,
            "rejected_tasks": 2,
            "total_tasks": 10,
            "blocked": False,
        }
    ]
