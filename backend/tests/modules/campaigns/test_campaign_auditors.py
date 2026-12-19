from datetime import datetime, timezone
from uuid import UUID

import pytest

from src.app.modules.auth.models.Users import Role
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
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

    review_response = auditor_client.post(f"/task_assignments/reject/{assignment.id}")
    assert review_response.status_code == 200
    assert review_response.json()["status"] == "REJECTED_PENDING"

    removal_response = requester_client.delete(
        f"/campaigns/{campaign_id}/auditors/{user.id}"
    )
    assert removal_response.status_code == 204
