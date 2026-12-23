from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlmodel import select
from src.app.core.config import settings
from src.app.core.exceptions import ForbiddenException
from src.app.core.storage import object_storage
from src.app.core.encryption import decode_key, decrypt_text
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.audit.services.quality_metric_service import (
    update_quality_metric_for_assignment,
)
from src.app.modules.audit.services.ranking_service import fetch_ranking
from src.app.modules.auth.models.Users import User
from src.app.modules.auth.services.users_service import remove_user
from src.app.modules.auth.utils.email_crypto import decrypt_email
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignStatus,
)
from src.app.modules.audit.services.quality_worker import auto_accept_submissions
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
    PaymentOperationType,
)
from src.app.modules.finance.models.PendingStripeAccountClosure import PendingStripeAccountClosure
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.monitoring.services.account_closure import close_confirmed_account
from src.app.modules.monitoring.models.AccessLog import AccessLog, Action
from src.app.modules.monitoring.models.StorageCleanup import StorageCleanup
from src.app.modules.monitoring.services.privacy_worker import (
    anonymize_due_accounts,
    cleanup_storage_outbox,
    detach_finalized_assignments_for_anonymized_users,
    finish_fully_accepted_campaigns,
    purge_due_campaign_tasks,
)
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.ExportJob import ExportJob
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task


@pytest_asyncio.fixture
async def enforce_foreign_keys(db_session, user, requester_user):
    await db_session.commit()
    await db_session.execute(text("PRAGMA foreign_keys = ON"))
    assert (await db_session.execute(text("PRAGMA foreign_keys"))).scalar_one() == 1
    try:
        yield
    finally:
        await db_session.rollback()
        await db_session.execute(text("PRAGMA foreign_keys = OFF"))


@pytest.mark.asyncio
async def test_campaign_is_finished_once_all_required_assignments_are_accepted(
    db_session,
    requester_user: User,
    user: User,
):
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Complete campaign",
        description="",
        auto_accept_delay_hours=48,
        status=CampaignStatus.ACTIVE,
    )
    db_session.add(campaign)
    await db_session.commit()
    await db_session.refresh(campaign)

    task = Task(
        campaign_id=campaign.id,
        data_json={"instruction": "Test task"},
        reward=Decimal("1.00"),
        required_assignments=1,
        owner_id=requester_user.id,
    )
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    db_session.add(
        TaskAssignment(
            task_id=task.id,
            worker_id=user.id,
            status=TaskAssignmentStatus.ACCEPTED,
            result_data_json={"answer": "result"},
        )
    )
    await db_session.commit()

    finished_count = await finish_fully_accepted_campaigns(
        db_session,
        datetime.now(timezone.utc),
    )
    await db_session.refresh(campaign)

    assert finished_count == 1
    assert campaign.status == CampaignStatus.FINISHED
    assert campaign.completed_at is not None


@pytest.mark.asyncio
async def test_campaign_retention_deletes_task_resources_but_keeps_assignment_history(
    db_session,
    requester_user: User,
    user: User,
    localstack,
):
    now = datetime.now(timezone.utc)
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Expired campaign",
        description="",
        auto_accept_delay_hours=48,
        status=CampaignStatus.FINISHED,
        completed_at=now - timedelta(days=31),
    )
    db_session.add(campaign)
    await db_session.commit()
    await db_session.refresh(campaign)

    task = Task(
        campaign_id=campaign.id,
        data_json={"instruction": "Private task title"},
        reward=Decimal("1.00"),
        owner_id=requester_user.id,
    )
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.ACCEPTED,
        result_data_json={"answer": "private result"},
    )
    resource = ResourceFile(
        task_id=task.id,
        storage_path="tasks/retained-file.png",
        original_name="private.png",
    )
    response_file = AssignmentResponseFile(
        assignment_id=assignment.id,
        question_key="answer",
        storage_path="assignment-responses/retained-file.png",
        original_name="answer.png",
        content_type="image/png",
        size_bytes=7,
    )
    localstack.objects[resource.storage_path] = (b"private", "image/png")
    localstack.objects[response_file.storage_path] = (b"answer!", "image/png")
    db_session.add_all([assignment, resource, response_file])
    await db_session.commit()
    await db_session.refresh(assignment)

    purged_count = await purge_due_campaign_tasks(db_session, now)
    await db_session.refresh(assignment)

    assert purged_count == 1
    assert await db_session.get(Task, task.id) is None
    assert assignment.task_id is None
    assert assignment.worker_id is None
    assert assignment.worker_history_id == user.history_id
    assert assignment.task_title == "Task removed"
    assert assignment.result_data_json is None
    assert assignment.draft_data_json is None
    assert (await db_session.exec(select(ResourceFile))).all() == []
    assert (await db_session.exec(select(AssignmentResponseFile))).all() == []
    assert resource.storage_path not in localstack.objects
    assert response_file.storage_path not in localstack.objects


@pytest.mark.asyncio
async def test_due_account_anonymization_revokes_sessions_and_detaches_access_logs(
    db_session,
    user: User,
    fake_redis,
):
    now = datetime.now(timezone.utc)
    user.deletion_requested_at = now - timedelta(days=8)
    session_id = "session-to-revoke"
    fake_redis.data[f"session:{session_id}"] = (
        '{"session_id":"session-to-revoke","created_at":"2026-01-01T00:00:00+00:00",'
        f'"device":"test","ip":null,"user_id":"{user.id}","username":"{user.username}",'
        '"roles":["worker"],"is_superuser":false,"is_totp_enabled":false,'
        '"is_blocked":false,"remember_me":false,"avatar_url":null}'
    )
    fake_redis.data[f"user_session:{user.id}"] = {session_id}
    db_session.add(
        AccessLog(
            file_id=user.id,
            user_id=user.id,
            action=Action.OPEN_FILE,
        )
    )
    await db_session.commit()

    anonymized_count = await anonymize_due_accounts(db_session, fake_redis, now)
    await db_session.refresh(user)
    access_log = (await db_session.exec(select(AccessLog))).one()

    assert anonymized_count == 1
    assert user.is_anonymized
    assert user.is_blocked
    assert user.roles == []
    assert user.username.startswith("deleted_")
    assert decrypt_email(user.email).endswith("@anonymized.invalid")
    assert access_log.user_id is None
    assert await fake_redis.get(f"session:{session_id}") is None


@pytest.mark.asyncio
async def test_anonymization_preserves_results_and_encrypted_email(
    db_session,
    requester_user: User,
    user: User,
    fake_redis,
):
    now = datetime.now(timezone.utc)
    user.deletion_requested_at = now - timedelta(days=8)
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Campaign",
        description="",
    )
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Test task"},
        reward=Decimal("1.00"),
    )
    accepted = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.ACCEPTED,
        result_data_json={"answer": "accepted"},
        draft_data_json={"answer": "draft"},
    )
    submitted = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        result_data_json={"answer": "submitted"},
    )
    metric = QualityMetric(user_id=user.id, total_tasks=settings.MIN_RANKING_TASK_NUMBER)
    db_session.add_all([campaign, task, accepted, submitted, user, metric])
    await db_session.commit()

    assert all(entry["user_id"] != user.id for entry in await fetch_ranking(db_session))
    await anonymize_due_accounts(db_session, fake_redis, now)
    await db_session.exec(select(User))
    await db_session.commit()
    await db_session.refresh(user)
    await db_session.refresh(accepted)
    await db_session.refresh(submitted)

    assert decrypt_email(user.email).endswith("@anonymized.invalid")
    assert accepted.worker_id is None
    assert accepted.result_data_json == {"answer": "accepted"}
    assert accepted.draft_data_json is None
    assert submitted.worker_id == user.id
    assert submitted.result_data_json == {"answer": "submitted"}
    assert await db_session.get(QualityMetric, user.id) is None

    submitted.status = TaskAssignmentStatus.ACCEPTED
    db_session.add(submitted)
    assert await update_quality_metric_for_assignment(
        db_session, submitted, TaskAssignmentStatus.ACCEPTED
    ) is None
    await db_session.commit()
    assert await db_session.get(QualityMetric, user.id) is None
    assert await detach_finalized_assignments_for_anonymized_users(db_session) == 1
    await db_session.refresh(submitted)
    assert submitted.worker_id is None
    assert submitted.result_data_json == {"answer": "submitted"}


@pytest.mark.asyncio
async def test_closure_waits_for_payments_then_transfers_campaign_and_late_payout(
    db_session, requester_user, user, fake_redis, localstack, enforce_foreign_keys
):
    now = datetime.now(timezone.utc)
    user_id = user.id
    user.deletion_requested_at = now
    user.closure_confirmed = True
    user.is_blocked = True
    user.stripe_account_id = "acct_test_closure"
    owner_wallet = await db_session.get(Wallet, user_id)
    owner_wallet.available_balance = Decimal("10")
    owner_wallet.locked_balance = Decimal("2.50")
    other_wallet = await db_session.get(Wallet, requester_user.id)
    other_wallet.locked_balance = Decimal("2.50")
    campaign = Campaign(
        requester_id=user_id, title="Private", description="Private",
        status=CampaignStatus.PAUSED, locked_budget=Decimal("2.50"),
        auto_accept_delay_hours=1,
    )
    other_campaign = Campaign(
        requester_id=requester_user.id, title="Other", description="",
        status=CampaignStatus.ACTIVE, locked_budget=Decimal("2.50"),
        auto_accept_delay_hours=1,
    )
    draft_campaign = Campaign(
        requester_id=user_id, title="Private draft", description="", status=CampaignStatus.DRAFT
    )
    task = Task(campaign_id=campaign.id, owner_id=user_id, reward=Decimal("2.50"),
                data_json={"instruction": "Preserve instruction"})
    other_task = Task(campaign_id=other_campaign.id, owner_id=requester_user.id,
                      reward=Decimal("2.50"), data_json={"instruction": "Other task"})
    draft_task = Task(
        campaign_id=draft_campaign.id, owner_id=user_id, reward=Decimal("1"),
        data_json={"instruction": "Private draft"},
    )
    shared = ResourceFile(task_id=draft_task.id, storage_path="draft/shared.png", original_name="shared.png")
    other_shared = ResourceFile(task_id=other_task.id, storage_path="draft/shared.png", original_name="shared.png")
    private = ResourceFile(task_id=draft_task.id, storage_path="draft/private.png", original_name="private.png")
    localstack.objects["draft/shared.png"] = (b"shared", "image/png")
    localstack.objects["draft/private.png"] = (b"private", "image/png")
    incoming = TaskAssignment(
        task_id=task.id, worker_id=requester_user.id, status=TaskAssignmentStatus.SUBMITTED,
        submitted_at=now - timedelta(hours=2), result_data_json={"answer": "incoming"},
    )
    outgoing = TaskAssignment(
        task_id=other_task.id, worker_id=user_id, status=TaskAssignmentStatus.SUBMITTED,
        submitted_at=now - timedelta(hours=2), result_data_json={"answer": "outgoing"},
    )
    pending = PaymentOperation(
        user_id=user_id, amount=Decimal("1"), type=PaymentOperationType.DEPOSIT,
        status=PaymentOperationStatus.PENDING, provider="stripe",
    )
    db_session.add_all([user, owner_wallet, other_wallet, campaign, other_campaign, draft_campaign,
                        task, other_task, draft_task, shared, other_shared, private, incoming, outgoing, pending])
    await db_session.commit()
    pending_id = pending.id
    campaign_id, draft_campaign_id, draft_task_id = campaign.id, draft_campaign.id, draft_task.id
    assert not await close_confirmed_account(db_session, fake_redis, user_id)
    pending = await db_session.get(PaymentOperation, pending_id)
    pending.status = PaymentOperationStatus.FAILED
    db_session.add(pending)
    await db_session.commit()

    job = ExportJob(user_id=user_id, campaign_id=campaign_id, status="PROCESSING")
    db_session.add(job)
    await db_session.commit()
    job_id = job.id
    assert not await close_confirmed_account(db_session, fake_redis, user_id)
    job = await db_session.get(ExportJob, job_id)
    job.status = "COMPLETED"
    db_session.add(job)
    owner_wallet = await db_session.get(Wallet, user_id)
    owner_wallet.locked_balance = Decimal("3")
    db_session.add(owner_wallet)
    await db_session.commit()
    with pytest.raises(RuntimeError, match="unreconciled locked funds"):
        await close_confirmed_account(db_session, fake_redis, user_id)
    await db_session.rollback()
    owner_wallet = await db_session.get(Wallet, user_id)
    owner_wallet.locked_balance = Decimal("2.50")
    db_session.add(owner_wallet)
    await db_session.commit()

    assert await close_confirmed_account(db_session, fake_redis, user_id)
    assert not await close_confirmed_account(db_session, fake_redis, user_id)
    assert await db_session.get(User, user_id) is None
    assert await db_session.get(Campaign, draft_campaign_id) is None
    assert await db_session.get(Task, draft_task_id) is None
    assert await cleanup_storage_outbox(db_session, now) == 1
    assert "draft/private.png" not in localstack.objects
    assert "draft/shared.png" in localstack.objects
    pending_stripe = (await db_session.exec(select(PendingStripeAccountClosure))).one()
    assert "acct_test_closure" not in pending_stripe.encrypted_account_id
    assert decrypt_text(
        pending_stripe.encrypted_account_id,
        decode_key(settings.EMAIL_ENCRYPTION_KEY),
        b"annotio:stripe-account-closure:v1",
    ) == "acct_test_closure"
    await db_session.refresh(campaign)
    await db_session.refresh(task)
    await db_session.refresh(outgoing)
    assert campaign.requester_id == task.owner_id == SYSTEM_USER_ID
    assert campaign.title == "Closed account campaign"
    assert task.data_json["instruction"] == "Preserve instruction"
    assert outgoing.worker_id is None and outgoing.platform_payout
    assert outgoing.result_data_json == {"answer": "outgoing"}
    system_wallet = await db_session.get(Wallet, SYSTEM_USER_ID)
    assert system_wallet.available_balance == Decimal("10")
    assert system_wallet.locked_balance == Decimal("2.50")

    await auto_accept_submissions(db_session, now)
    await db_session.refresh(system_wallet)
    await db_session.refresh(outgoing)
    await db_session.refresh(incoming)
    assert incoming.status == outgoing.status == TaskAssignmentStatus.ACCEPTED
    assert outgoing.result_data_json == {"answer": "outgoing"}
    assert system_wallet.available_balance == Decimal("12.50")
    assert system_wallet.locked_balance == 0


@pytest.mark.asyncio
async def test_account_request_pauses_campaign_and_retains_open_budget(
    db_session, requester_user, user, fake_redis
):
    wallet = await db_session.get(Wallet, requester_user.id)
    wallet.available_balance = Decimal("3")
    wallet.locked_balance = Decimal("10")
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Campaign",
        description="",
        status=CampaignStatus.ACTIVE,
        locked_budget=Decimal("10"),
    )
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        reward=Decimal("2"),
        data_json={"instruction": "Keep"},
    )
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        result_data_json={"answer": "Keep"},
    )
    db_session.add_all([wallet, campaign, task, assignment])
    await db_session.commit()
    await remove_user(fake_redis, db_session, requester_user.id)
    await db_session.refresh(campaign)
    await db_session.refresh(wallet)
    await db_session.refresh(requester_user)
    assert campaign.status == CampaignStatus.PAUSED
    assert campaign.locked_budget == Decimal("2")
    assert wallet.locked_balance == Decimal("2")
    assert wallet.available_balance == Decimal("11")
    assert requester_user.is_anonymized
    assert requester_user.is_blocked
    assert requester_user.username.startswith("deleted_")


@pytest.mark.asyncio
async def test_admin_cannot_close_account_with_funds(db_session, user, fake_redis):
    wallet = await db_session.get(Wallet, user.id)
    wallet.available_balance = Decimal("1")
    db_session.add(wallet)
    await db_session.commit()
    with pytest.raises(ForbiddenException) as error:
        await remove_user(fake_redis, db_session, user.id, is_admin=True)
    assert error.value.status_code == 403
    await db_session.refresh(user)
    assert not user.closure_confirmed
    assert user.deletion_requested_at is None


@pytest.mark.asyncio
async def test_storage_cleanup_preserves_a_referenced_resource(db_session, requester_user, localstack):
    campaign = Campaign(requester_id=requester_user.id, title="Campaign", description="")
    task = Task(campaign_id=campaign.id, owner_id=requester_user.id, reward=Decimal("1"))
    resource = ResourceFile(task_id=task.id, storage_path="reused.png", original_name="reused.png")
    localstack.objects["reused.png"] = (b"retained", "image/png")
    db_session.add_all([campaign, task, resource, StorageCleanup(storage_path="reused.png")])
    await db_session.commit()
    assert await cleanup_storage_outbox(db_session, datetime.now(timezone.utc)) == 0
    assert "reused.png" in localstack.objects
    assert await db_session.get(StorageCleanup, "reused.png") is None


@pytest.mark.asyncio
async def test_retention_persists_failed_storage_deletions_and_removes_exports(
    db_session, requester_user, localstack, enforce_foreign_keys, monkeypatch
):
    now = datetime.now(timezone.utc)
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Campaign",
        description="",
        status=CampaignStatus.FINISHED,
        completed_at=now - timedelta(days=31),
    )
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        reward=Decimal("1"),
        data_json={"instruction": "Test"},
    )
    resource = ResourceFile(task_id=task.id, storage_path="tasks/test-retention.png", original_name="test.png")
    job = ExportJob(
        user_id=requester_user.id, campaign_id=campaign.id, status="READY",
        storage_path="exports/test-retention.zip",
    )
    localstack.objects[resource.storage_path] = (b"file", "image/png")
    localstack.objects[job.storage_path] = (b"zip", "application/zip")
    db_session.add_all([campaign, task, resource, job])
    await db_session.commit()
    task_id, job_id, resource_path = task.id, job.id, resource.storage_path

    async def fail_one_delete(path):
        if path == resource_path:
            raise RuntimeError("Storage unavailable")
        await localstack.delete(path)

    monkeypatch.setattr(object_storage, "delete", fail_one_delete)
    with pytest.raises(RuntimeError, match="retained storage objects"):
        await purge_due_campaign_tasks(db_session, now)
    assert await db_session.get(Task, task_id) is None
    assert await db_session.get(ExportJob, job_id) is None
    assert resource_path in localstack.objects

    monkeypatch.setattr(object_storage, "delete", localstack.delete)
    assert await cleanup_storage_outbox(db_session, now) == 1
    assert resource_path not in localstack.objects
