from uuid import UUID

import pytest

from src.app.modules.auth.models.Users import Role
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment, TaskAssignmentStatus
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
            "acceptance_strategy": "auditor_required",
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
        result_data_json={"answer": "submitted answer"},
    )
    db_session.add(assignment)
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
    assert queue_response.json()[0]["assignment_id"] == str(assignment.id)
    assert queue_response.json()[0]["campaign_title"] == "Audited campaign"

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
