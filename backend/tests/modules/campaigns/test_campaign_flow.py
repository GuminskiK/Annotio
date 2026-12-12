from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

import pytest

from src.app.core.config import settings
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.services.transaction_service import pay_the_worker
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.campaigns.services.campaign_service import (
    advance_requested_campaign_pauses,
)
from tests.conf_and_utils.variables_and_payloads import campaign_payload, task_payload


@pytest.mark.asyncio
async def test_create_tasks_and_activate_campaign(
    requester_client,
    requester_user,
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

    task_response = requester_client.post(
        "/tasks",
        json=task_payload(campaign_id, reward="2.50"),
    )
    assert task_response.status_code == 201

    activate_response = requester_client.patch(f"/campaigns/{campaign_id}/activate")
    assert activate_response.status_code == 200

    campaign = await db_session.get(Campaign, UUID(campaign_id))
    assert campaign is not None
    assert campaign.status == CampaignStatus.ACTIVE
    assert campaign.locked_budget == Decimal("5.00")

    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("5.00")
    assert wallet.locked_balance == Decimal("5.00")


@pytest.mark.asyncio
async def test_task_rejects_negative_reward(requester_client):
    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    assert campaign_response.status_code == 201

    response = requester_client.post(
        "/tasks",
        json=task_payload(campaign_response.json()["id"], reward="-1.00"),
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_task_rejects_too_short_time_limit(requester_client):
    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    assert campaign_response.status_code == 201

    response = requester_client.post(
        "/tasks",
        json=task_payload(
            campaign_response.json()["id"],
            time_limit_minutes=settings.MIN_TASK_TIME_LIMIT_MINUTES - 1,
        ),
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_active_campaign_cannot_be_modified(
    requester_client,
    requester_user,
    db_session,
):
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("10.00")
    db_session.add(wallet)
    await db_session.commit()

    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    campaign_id = campaign_response.json()["id"]
    task_response = requester_client.post("/tasks", json=task_payload(campaign_id))
    assert task_response.status_code == 201
    assert requester_client.patch(f"/campaigns/{campaign_id}/activate").status_code == 200

    response = requester_client.patch(
        f"/campaigns/{campaign_id}",
        json={"title": "Should not change"},
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_campaign_activation_requires_available_funds(
    requester_client,
):
    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    campaign_id = campaign_response.json()["id"]
    task_response = requester_client.post("/tasks", json=task_payload(campaign_id))
    assert task_response.status_code == 201

    response = requester_client.patch(f"/campaigns/{campaign_id}/activate")

    assert response.status_code == 400
    assert response.json()["detail"] == "Insufficient available balance"


@pytest.mark.asyncio
async def test_campaign_requires_a_task_and_positive_required_assignments(
    requester_client,
):
    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    assert campaign_response.status_code == 201
    campaign_id = campaign_response.json()["id"]

    activation_response = requester_client.patch(
        f"/campaigns/{campaign_id}/activate"
    )
    assert activation_response.status_code == 400
    assert activation_response.json()["detail"] == (
        "A campaign needs at least one task before publishing"
    )

    task_response = requester_client.post(
        "/tasks",
        json=task_payload(campaign_id, required_assignments=0),
    )
    assert task_response.status_code == 422
    valid_task = requester_client.post(
        "/tasks",
        json=task_payload(campaign_id),
    )
    assert valid_task.status_code == 201
    invalid_update = requester_client.patch(
        f"/tasks/{valid_task.json()['id']}",
        json={"required_assignments": 0},
    )
    assert invalid_update.status_code == 422


@pytest.mark.asyncio
async def test_pause_resume_and_delete_preserve_assignment_history(
    requester_client,
    requester_user,
    db_session,
):
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("10.00")
    db_session.add(wallet)
    await db_session.commit()

    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    campaign_id = campaign_response.json()["id"]
    task_response = requester_client.post(
        "/tasks",
        json=task_payload(campaign_id, reward="2.50"),
    )
    task_id = task_response.json()["id"]
    assert requester_client.patch(
        f"/campaigns/{campaign_id}/activate"
    ).status_code == 200

    assignment = TaskAssignment(
        task_id=UUID(task_id),
        worker_id=requester_user.id,
        status=TaskAssignmentStatus.RESERVED,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=20),
    )
    db_session.add(assignment)
    await db_session.commit()
    await db_session.refresh(assignment)

    pause_response = requester_client.patch(f"/campaigns/{campaign_id}/pause")
    assert pause_response.status_code == 200
    assert pause_response.json()["status"] == "pausing"
    assert pause_response.json()["pause_pending_assignments"] == 1
    assert pause_response.json()["pause_estimated_at"] is not None
    assert requester_client.get(
        f"/tasks?campaign_id={campaign_id}&available_only=true"
    ).json()["total"] == 0
    assert requester_client.post(
        "/task_assignments/reserve",
        json={"task_id": task_id},
    ).status_code == 404

    assignment.status = TaskAssignmentStatus.EXPIRED
    db_session.add(assignment)
    await db_session.commit()
    assert await advance_requested_campaign_pauses(
        db_session,
        datetime.now(timezone.utc),
    ) == 1

    campaign = await db_session.get(Campaign, UUID(campaign_id))
    assert campaign is not None
    assert campaign.status == CampaignStatus.PAUSED
    assert campaign.paused_at is not None
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("10.00")
    assert wallet.locked_balance == Decimal("0.00")

    assert requester_client.patch(
        f"/campaigns/{campaign_id}",
        json={"title": "Updated while paused"},
    ).status_code == 200
    assert requester_client.patch(
        f"/tasks/{task_id}",
        json={"reward": "3.00", "required_assignments": 1},
    ).status_code == 200

    resume_response = requester_client.patch(f"/campaigns/{campaign_id}/resume")
    assert resume_response.status_code == 200
    assert resume_response.json()["status"] == "active"
    assert resume_response.json()["locked_budget"] == "3.00"
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("7.00")
    assert wallet.locked_balance == Decimal("3.00")

    assert requester_client.patch(
        f"/campaigns/{campaign_id}",
        json={"title": "Cannot update while active"},
    ).status_code == 400
    assert requester_client.patch(
        f"/tasks/{task_id}",
        json={"reward": "4.00"},
    ).status_code == 400
    assert requester_client.delete(f"/tasks/{task_id}").status_code == 400
    assert requester_client.delete(f"/campaigns/{campaign_id}").status_code == 400

    pause_response = requester_client.patch(f"/campaigns/{campaign_id}/pause")
    assert pause_response.status_code == 200
    assert pause_response.json()["status"] == "paused"
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("10.00")
    assert wallet.locked_balance == Decimal("0.00")

    assert requester_client.delete(f"/tasks/{task_id}").status_code == 204
    await db_session.refresh(assignment)
    assert assignment.task_id is None
    assert assignment.status == TaskAssignmentStatus.EXPIRED
    assert assignment.task_title
    assert assignment.result_data_json is None

    assert requester_client.delete(f"/campaigns/{campaign_id}").status_code == 204
    assert await db_session.get(Campaign, UUID(campaign_id)) is None
    assert await db_session.get(TaskAssignment, assignment.id) is not None


@pytest.mark.asyncio
async def test_resume_only_relocks_budget_for_uncompleted_assignments(
    requester_client,
    requester_user,
    user,
    db_session,
):
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("10.00")
    db_session.add(wallet)
    await db_session.commit()

    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    campaign_id = campaign_response.json()["id"]
    task_response = requester_client.post(
        "/tasks",
        json=task_payload(
            campaign_id,
            reward="2.50",
            required_assignments=2,
        ),
    )
    task_id = UUID(task_response.json()["id"])
    assert requester_client.patch(
        f"/campaigns/{campaign_id}/activate"
    ).status_code == 200

    assignment = TaskAssignment(
        task_id=task_id,
        worker_id=user.id,
        status=TaskAssignmentStatus.ACCEPTED,
    )
    db_session.add(assignment)
    await db_session.commit()
    await pay_the_worker(
        db_session,
        user.id,
        UUID(campaign_id),
        Decimal("2.50"),
        assignment.id,
    )

    pause_response = requester_client.patch(f"/campaigns/{campaign_id}/pause")
    assert pause_response.status_code == 200
    assert pause_response.json()["status"] == "paused"
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("7.50")
    assert wallet.locked_balance == Decimal("0.00")

    resume_response = requester_client.patch(f"/campaigns/{campaign_id}/resume")
    assert resume_response.status_code == 200
    assert resume_response.json()["locked_budget"] == "2.50"
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("5.00")
    assert wallet.locked_balance == Decimal("2.50")


@pytest.mark.asyncio
async def test_task_content_type_cannot_be_changed_to_mismatch_uploaded_files(
    requester_client,
    db_session,
):
    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    task_payload_data = task_payload(
        campaign_response.json()["id"],
        task_content_type="image",
        task_answer_type="annotation",
    )
    task_payload_data["data_json"]["annotation_labels"] = ["cat"]
    task_response = requester_client.post("/tasks", json=task_payload_data)
    assert task_response.status_code == 201
    task_id = UUID(task_response.json()["id"])
    db_session.add(
        ResourceFile(
            task_id=task_id,
            storage_path="tasks/example.jpg",
            original_name="example.jpg",
            content_type="image/jpeg",
            size_bytes=1,
        )
    )
    await db_session.commit()

    response = requester_client.patch(
        f"/tasks/{task_id}",
        json={"task_content_type": "video"},
    )

    assert response.status_code == 400
    assert "incompatible" in response.json()["detail"]
