from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import pytest

from src.app.modules.audit.models.AuditEntry import AuditEntry, DecisionType
from src.app.modules.audit.models.Dispute import Dispute, DisputeStatus
from src.app.modules.auth.models.Users import Role
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task
from tests.conf_and_utils.variables_and_payloads import TEST_USER_PASSWORD, task_payload


@pytest.mark.asyncio
async def test_requester_invites_auditor_and_auditor_reviews_campaign_task(
    requester_client,
    requester_user,
    user,
    client_factory,
    db_session,
):
    user.roles = [Role.WORKER, Role.AUDITOR]
    db_session.add(user)
    await db_session.commit()

    auditor_client = client_factory()
    login_response = auditor_client.post(
        "/auth/login",
        data={"username": user.username, "password": TEST_USER_PASSWORD},
    )
    assert login_response.status_code == 200
    csrf_response = auditor_client.get("/auth/csrf")
    assert csrf_response.status_code == 200
    auditor_client.headers.update({"X-CSRF-Token": csrf_response.json()["csrf_token"]})

    campaign_response = requester_client.post(
        "/campaigns",
        json={
            "title": "Audited campaign",
            "description": "Campaign with an assigned auditor",
            "auto_accept_delay_hours": 48,
            "status": "draft",
        },
    )
    assert campaign_response.status_code == 201
    campaign_id = campaign_response.json()["id"]

    task_response = requester_client.post(
        "/tasks",
        json=task_payload(campaign_id),
    )
    assert task_response.status_code == 201
    task_id = task_response.json()["id"]

    assignment = TaskAssignment(
        task_id=UUID(task_id),
        worker_id=requester_user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        submitted_at=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
        result_data_json={"answer": "submitted answer"},
    )
    missing_submission_time = TaskAssignment(
        task_id=UUID(task_id),
        worker_id=requester_user.id,
        status=TaskAssignmentStatus.SUBMITTED,
    )
    db_session.add(assignment)
    db_session.add(missing_submission_time)
    await db_session.commit()
    await db_session.refresh(assignment)

    unauthorized_view = auditor_client.get(f"/task_assignments/{assignment.id}/view")
    assert unauthorized_view.status_code == 403

    non_auditor_invite = requester_client.post(
        f"/campaigns/{campaign_id}/auditors",
        json={"username": requester_user.username},
    )
    assert non_auditor_invite.status_code == 400

    invite_response = requester_client.post(
        f"/campaigns/{campaign_id}/auditors",
        json={"username": user.username},
    )
    assert invite_response.status_code == 201
    assert invite_response.json()["auditor_id"] == str(user.id)
    duplicate_invite = requester_client.post(
        f"/campaigns/{campaign_id}/auditors",
        json={"username": user.username},
    )
    assert duplicate_invite.status_code == 409

    members_response = requester_client.get(f"/campaigns/{campaign_id}/auditors")
    assert members_response.status_code == 200
    assert members_response.json() == [
        {"auditor_id": str(user.id), "username": user.username}
    ]

    queue_response = auditor_client.get("/task_assignments/review-queue")
    assert queue_response.status_code == 200
    queue = {item["assignment_id"]: item for item in queue_response.json()}
    item = queue[str(assignment.id)]
    assert item["campaign_title"] == "Audited campaign"
    assert datetime.fromisoformat(item["submitted_at"].replace("Z", "+00:00")) == datetime(
        2026, 1, 1, 12, 0, tzinfo=timezone.utc
    )
    assert datetime.fromisoformat(item["auto_accept_at"].replace("Z", "+00:00")) == datetime(
        2026, 1, 3, 12, 0, tzinfo=timezone.utc
    )
    assert queue[str(missing_submission_time.id)]["auto_accept_at"] is None
    update_response = requester_client.patch(
        f"/campaigns/{campaign_id}",
        json={"auto_accept_delay_hours": 1},
    )
    assert update_response.status_code == 200
    updated_queue = auditor_client.get("/task_assignments/review-queue").json()
    updated_item = next(item for item in updated_queue if item["assignment_id"] == str(assignment.id))
    assert datetime.fromisoformat(updated_item["auto_accept_at"].replace("Z", "+00:00")) == datetime(
        2026, 1, 1, 13, 0, tzinfo=timezone.utc
    )

    view_response = auditor_client.get(f"/task_assignments/{assignment.id}/view")
    assert view_response.status_code == 200
    assert view_response.json()["result_data_json"]["answer"] == "submitted answer"

    missing_reason_response = auditor_client.post(
        f"/task_assignments/reject/{assignment.id}"
    )
    assert missing_reason_response.status_code == 422

    review_response = auditor_client.post(
        f"/task_assignments/reject/{assignment.id}",
        json={"reason": "The answer does not address the question."},
    )
    assert review_response.status_code == 200
    assert review_response.json()["status"] == "REJECTED_PENDING"
    worker_history = requester_client.get("/task_assignments/mine")
    assert worker_history.status_code == 200
    rejected = next(
        item for item in worker_history.json() if item["id"] == str(assignment.id)
    )
    assert rejected["rejection_reason"] == "The answer does not address the question."

    removal_response = requester_client.delete(
        f"/campaigns/{campaign_id}/auditors/{user.id}"
    )
    assert removal_response.status_code == 204


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("decision", "assignment_status", "dispute_status"),
    [
        ("worker_won", "ACCEPTED", DisputeStatus.RESOLVED_ACCEPTED),
        ("auditor_won", "REJECTED", DisputeStatus.RESOLVED_REJECTED),
    ],
)
async def test_admin_reviews_and_resolves_dispute(
    decision,
    assignment_status,
    dispute_status,
    requester_client,
    requester_user,
    user,
    override_admin,
    db_session,
):
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Dispute test campaign",
        description="Campaign for admin dispute resolution",
        status=CampaignStatus.ACTIVE,
        locked_budget=Decimal("10.00"),
    )
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Review this answer"},
        reward=Decimal("2.50"),
    )
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.DISPUTED,
        result_data_json={"answer": "worker answer"},
    )
    dispute = Dispute(
        assignment_id=assignment.id,
        worker_reason="The answer satisfies the task instructions.",
    )
    rejection = AuditEntry(
        assignment_id=assignment.id,
        auditor_id=requester_user.id,
        decision=DecisionType.REJECT,
        reason="The answer is incomplete.",
    )
    assert override_admin.is_superuser
    requester_wallet = await db_session.get(Wallet, requester_user.id)
    assert requester_wallet is not None
    requester_wallet.locked_balance = Decimal("10.00")
    requester_wallet.available_balance = Decimal("10.00")
    db_session.add_all(
        [campaign, task, assignment, dispute, rejection, requester_wallet]
    )
    await db_session.commit()
    await db_session.refresh(assignment)

    queue_response = requester_client.get("/task_assignments/admin-disputes")
    assert queue_response.status_code == 200
    queue_item = next(
        item
        for item in queue_response.json()
        if item["assignment_id"] == str(assignment.id)
    )
    assert queue_item["task_title"] == "Review this answer"
    assert queue_item["campaign_title"] == "Dispute test campaign"
    assert queue_item["rejection_reason"] == "The answer is incomplete."
    assert queue_item["worker_reason"] == dispute.worker_reason

    detail_response = requester_client.get(
        f"/task_assignments/admin-disputes/{assignment.id}"
    )
    assert detail_response.status_code == 200
    assignment_response = requester_client.get(
        f"/task_assignments/{assignment.id}/view"
    )
    assert assignment_response.status_code == 200
    assert assignment_response.json()["result_data_json"]["answer"] == "worker answer"

    resolution_response = requester_client.post(
        f"/task_assignments/admin-disputes/{assignment.id}/resolve",
        json={"decision": decision},
    )
    assert resolution_response.status_code == 200
    assert resolution_response.json()["status"] == assignment_status
    await db_session.refresh(dispute)
    assert dispute.status == dispute_status


@pytest.mark.asyncio
async def test_non_admin_cannot_list_disputes(requester_client):
    response = requester_client.get("/task_assignments/admin-disputes")
    assert response.status_code == 403
