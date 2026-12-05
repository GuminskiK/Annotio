from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlmodel import select

from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.Campaigns import (
    AcceptanceStrategy,
    Campaign,
    CampaignStatus,
)
from src.app.modules.monitoring.models.AccessLog import AccessLog, Action
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.monitoring.services.privacy_worker import (
    anonymize_due_accounts,
    finish_fully_accepted_campaigns,
    purge_due_campaign_tasks,
)
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "campaign_status",
    [CampaignStatus.ACTIVE, CampaignStatus.PAUSED],
)
async def test_campaign_is_finished_once_all_required_assignments_are_accepted(
    db_session,
    requester_user: User,
    user: User,
    campaign_status: CampaignStatus,
):
    campaign = Campaign(
        client_id=requester_user.id,
        title="Complete campaign",
        description="",
        acceptance_strategy=AcceptanceStrategy.AUTO_ACCEPT,
        status=campaign_status,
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
        client_id=requester_user.id,
        title="Expired campaign",
        description="",
        acceptance_strategy=AcceptanceStrategy.AUTO_ACCEPT,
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
        token="one-time-token",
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
    assert assignment.task_title == "Private task title"
    assert assignment.result_data_json is None
    assert assignment.token != "one-time-token"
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
    assert user.email.endswith("@anonymized.invalid")
    assert access_log.user_id is None
    assert await fake_redis.get(f"session:{session_id}") is None
