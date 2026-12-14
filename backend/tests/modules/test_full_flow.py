from asyncio import tasks
from decimal import Decimal
from uuid import UUID

import pytest
from sqlmodel import select

from src.app.modules.tasks.models.TaskAssignments import TaskAssignment, TaskAssignmentStatus
from src.app.modules.tasks.models.Tasks import Task
from src.app.core.config import settings
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.audit.models.QualityMetric import QualityMetric
from tests.conf_and_utils.variables_and_payloads import TEST_USER_EMAIL, campaign_payload, task_payload

@pytest.mark.asyncio
async def test_flow(
    requester_client,
    requester_user,
    authenticated_client,
    user,
    db_session,
):
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("10.00")
    db_session.add(wallet)
    await db_session.commit()

    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    assert campaign_response.status_code == 201
    campaign_id = campaign_response.json()["id"]

    my_campaigns_response = requester_client.get("/campaigns/mine")
    assert my_campaigns_response.status_code == 200
    assert [campaign["id"] for campaign in my_campaigns_response.json()] == [campaign_id]

    task_response = requester_client.post(
        "/tasks",
        json=task_payload(campaign_id, reward="2.50", required_assignments=1)
    )
    assert task_response.status_code == 201
    my_tasks_response = requester_client.get("/tasks/mine")
    assert my_tasks_response.status_code == 200
    assert [owned_task["id"] for owned_task in my_tasks_response.json()] == [task_response.json()["id"]]

    activate_response = requester_client.patch(f"/campaigns/{campaign_id}/activate")
    assert activate_response.status_code == 200

    campaign = await db_session.get(Campaign, UUID(campaign_id))
    assert campaign is not None
    assert campaign.status == CampaignStatus.ACTIVE
    assert campaign.locked_budget == Decimal("2.50")

    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("7.50")
    assert wallet.locked_balance == Decimal("2.50")

    tasks = authenticated_client.get(f"/tasks?campaign_id={campaign_id}")

    assert tasks.status_code == 200
    tasks_data = tasks.json()

    assert tasks_data["total"] == 1
    assert len(tasks_data["items"]) == 1
    assert tasks_data["items"][0]["campaign_title"] == "Test campaign"

    task = tasks_data["items"][0]

    assert task["id"] is not None
    assert task["campaign_id"] == campaign_id
    assert task["reward"] == "2.50"
    assert task["required_assignments"] == 1

    resp = authenticated_client.post(
        "/task_assignments/reserve",
        json={"task_id": task["id"]},
    )
    assert resp.status_code == 201
    first_reservation = resp.json()

    repeated_resp = authenticated_client.post(
        "/task_assignments/reserve",
        json={"task_id": task["id"]},
    )
    assert repeated_resp.status_code == 201
    assert repeated_resp.json()["id"] == first_reservation["id"]

    assignments = await db_session.exec(
        select(TaskAssignment).where(TaskAssignment.worker_id == user.id)
    )
    assignment = assignments.all()[0]

    assert assignment.task_id == UUID(task["id"])
    assert assignment.worker_id == user.id
    assert assignment.status == TaskAssignmentStatus.RESERVED
    assert assignment.reserved_at is not None
    assert assignment.expires_at is not None

    resp = authenticated_client.get(
        f"/task_assignments/{assignment.id}/view"
    )

    assert resp.status_code == 200
    assignment_view = resp.json()

    assert assignment_view["task_id"] == task["id"]
    assert assignment_view["task_content_type"] == "text"
    assert assignment_view["task_answer_type"] == "text"

    draft_response = authenticated_client.put(
        f"/task_assignments/{assignment.id}/draft",
        json={"draft_data_json": {"answer": "work in progress"}},
    )
    assert draft_response.status_code == 200
    assert draft_response.json()["draft_updated_at"] is not None
    assignment_view = authenticated_client.get(
        f"/task_assignments/{assignment.id}/view"
    ).json()
    assert assignment_view["draft_data_json"] == {"answer": "work in progress"}

    resp = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={"answer": "Resp test"},
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "SUBMITTED"
    assert resp.json()["submitted_at"] is not None

    assignment_result = await db_session.exec(
        select(TaskAssignment).where(
            TaskAssignment.id == assignment.id)
    )

    saved_assignment = assignment_result.one()

    assert saved_assignment.status == TaskAssignmentStatus.SUBMITTED
    assert saved_assignment.result_data_json == {
        "answer": "Resp test"
    }
    assert saved_assignment.draft_data_json is None
    assert saved_assignment.draft_updated_at is None
    assert saved_assignment.submitted_at is not None

    review_response = requester_client.post(
        f"/task_assignments/accept/{assignment.id}"
    )

    assert review_response.status_code == 200

    reviewed_assignment = review_response.json()

    assert reviewed_assignment["id"] == str(assignment.id)
    assert reviewed_assignment["status"] == "ACCEPTED"

    quality_metric = await db_session.get(QualityMetric, user.id)
    assert quality_metric is not None
    assert quality_metric.total_tasks == 1
    assert quality_metric.rejected_tasks == 0
    assert quality_metric.rejection_rate == 0.0

    personal_ranking_response = authenticated_client.get("/ranking/me")
    assert personal_ranking_response.status_code == 200
    assert personal_ranking_response.json()["rejection_rate"] == 0.0


    await db_session.refresh(wallet)
    assert wallet.locked_balance == Decimal("0.00")

    wallet = await db_session.get(Wallet, user.id)
    assert wallet.available_balance == Decimal("2.50")

    incomplete_task = Task(
        campaign_id=UUID(campaign_id),
        owner_id=requester_user.id,
        reward=Decimal("1.00"),
        required_assignments=2,
        data_json={"instruction": "Incomplete positive task"},
    )
    db_session.add(incomplete_task)
    await db_session.flush()
    db_session.add(
        TaskAssignment(
            task_id=incomplete_task.id,
            worker_id=user.id,
            status=TaskAssignmentStatus.ACCEPTED,
            result_data_json={"answer": "one accepted result"},
        )
    )
    await db_session.commit()

    resp = requester_client.get(f"/export/campaign/{campaign_id}")
    assert resp.status_code == 200
    export_data = resp.json()
    assert export_data["campaign_id"] == str(campaign_id)
    assert len(export_data["results"]) == 1
    assert export_data["results"][0]["task_id"] == str(task["id"])
    assert len(export_data["results"][0]["results"]) == 1
    assert export_data["results"][0]["results"][0]["answer"] == "Resp test"
    assert all(item["task_id"] != str(incomplete_task.id) for item in export_data["results"])

    resp = requester_client.get(f"/export/task/{task['id']}")
    assert resp.status_code == 200
    export_data = resp.json()
    assert export_data["task_id"] == str(task["id"])

    incomplete_export = requester_client.get(f"/export/task/{incomplete_task.id}")
    assert incomplete_export.status_code == 409

    worker_campaign_response = authenticated_client.get(
        f"/campaigns/{campaign_id}/worker-view"
    )
    assert worker_campaign_response.status_code == 200
    worker_campaign = worker_campaign_response.json()
    assert worker_campaign["creator_username"] == requester_user.username
    assert worker_campaign["creator_rejection_rate"] is None
    assert worker_campaign["stats"]["total_tasks"] == 2

    available_tasks_response = authenticated_client.get(
        f"/tasks?campaign_id={campaign_id}&available_only=true"
    )
    assert available_tasks_response.status_code == 200
    available_tasks = available_tasks_response.json()
    assert available_tasks["total"] == 0
    assert available_tasks["items"] == []

    resp = requester_client.get(f"/stats/task/{task['id']}")
    assert resp.status_code == 200
    stats_data = resp.json()

    assignment = TaskAssignment(
        task_id=UUID(task["id"]),
        worker_id=user.id,
        status=TaskAssignmentStatus.REJECTED_PENDING,
    )
    db_session.add(assignment)
    await db_session.commit()
    await db_session.refresh(assignment)

    forbidden_dispute = requester_client.post(
        f"/task_assignments/dispute/{assignment.id}",
        json={"worker_reason": "Nie jestem właścicielem tego assignmentu"},
    )
    assert forbidden_dispute.status_code == 403

    dispute_response = authenticated_client.post(
        f"/task_assignments/dispute/{assignment.id}",
        json={"worker_reason": "Proszę o ponowne sprawdzenie wyniku"},
    )
    assert dispute_response.status_code == 200
    assert dispute_response.json()["status"] == "DISPUTED"

    history_response = authenticated_client.get("/task_assignments/mine")
    assert history_response.status_code == 200
    history = history_response.json()
    disputed_history = next(item for item in history if item["id"] == str(assignment.id))
    assert disputed_history["task_title"] == task["data_json"]["instruction"]
    assert disputed_history["dispute_status"] == "OPEN"
    assert disputed_history["dispute_reason"] == "Proszę o ponowne sprawdzenie wyniku"
    assert "token" not in disputed_history

    stats_response = authenticated_client.get("/task_assignments/mine/stats")
    assert stats_response.status_code == 200
    assert stats_response.json() == {
        "total": 3,
        "active": 1,
        "completed": 2,
        "disputed": 1,
        "rejected": 0,
        "expired": 0,
    }
