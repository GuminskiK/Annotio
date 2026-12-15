from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlmodel import select
from src.app.core.config import settings
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.campaigns.services.campaign_service import (
    advance_campaign_lifecycle,
    release_assignment_reserve_if_campaign_stopped,
)
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.services.transaction_service import pay_the_worker
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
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
    assert task_response.json()["active"] is True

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
async def test_campaign_auto_accept_delay_is_bounded_by_config(requester_client):
    policy_response = requester_client.get("/campaigns/policy-config")
    assert policy_response.status_code == 200
    assert policy_response.json() == {
        "default_auto_accept_delay_hours": settings.AUTO_ACCEPT_DELAY_HOURS,
        "max_auto_accept_delay_hours": settings.MAX_AUTO_ACCEPT_DELAY_HOURS,
    }

    for delay in (-1, settings.MAX_AUTO_ACCEPT_DELAY_HOURS + 1):
        response = requester_client.post(
            "/campaigns",
            json={
                **campaign_payload(),
                "auto_accept_delay_hours": delay,
            },
        )
        assert response.status_code == 422


@pytest.mark.asyncio
async def test_media_and_pending_uploads_block_campaign_publication(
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
    media_payload = task_payload(
        campaign_id,
        task_content_type="image",
        task_answer_type="annotation",
    )
    media_payload["data_json"]["annotation_labels"] = ["object"]
    task_response = requester_client.post("/tasks", json=media_payload)
    assert task_response.status_code == 201
    task_id = UUID(task_response.json()["id"])

    response = requester_client.patch(f"/campaigns/{campaign_id}/activate")
    assert response.status_code == 400
    assert "needs at least one uploaded media file" in response.json()["detail"]

    db_session.add(
        ResourceFile(
            task_id=task_id,
            storage_path="tasks/publication-image.jpg",
            original_name="publication-image.jpg",
            content_type="image/jpeg",
            size_bytes=1,
        )
    )
    db_session.add(
        FileUploadSession(
            user_id=requester_user.id,
            client_upload_id=uuid4(),
            purpose="task_resource",
            task_id=task_id,
            storage_path="tasks/pending-publication-image.jpg",
            multipart_upload_id="pending-upload",
            original_name="pending.jpg",
            content_type="image/jpeg",
            size_bytes=1,
            part_size_bytes=5 * 1024 * 1024,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    await db_session.commit()

    response = requester_client.patch(f"/campaigns/{campaign_id}/activate")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "A campaign cannot be published while task files are uploading"
    )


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
        "A campaign needs at least one active task before publishing"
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
async def test_pause_resume_and_end_preserve_assignment_history(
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
    assert pause_response.json()["status"] == "paused"
    assert pause_response.json()["pause_pending_assignments"] == 1
    assert pause_response.json()["pause_estimated_at"] is not None
    assert pause_response.json()["paused_at"] is not None
    assert requester_client.get(
        f"/tasks?campaign_id={campaign_id}&available_only=true"
    ).json()["total"] == 0
    assert requester_client.post(
        "/task_assignments/reserve",
        json={"task_id": task_id},
    ).status_code == 404

    assignment.status = TaskAssignmentStatus.EXPIRED
    db_session.add(assignment)
    await release_assignment_reserve_if_campaign_stopped(
        db_session,
        assignment,
        TaskAssignmentStatus.RESERVED,
    )
    await db_session.commit()

    campaign = await db_session.get(Campaign, UUID(campaign_id))
    assert campaign is not None
    assert campaign.status == CampaignStatus.PAUSED
    assert campaign.paused_at is not None
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("10.00")
    assert wallet.locked_balance == Decimal("0.00")

    paused_update = requester_client.patch(
        f"/campaigns/{campaign_id}",
        json={
            "title": "Updated while paused",
            "auto_accept_delay_hours": 12,
        },
    )
    assert paused_update.status_code == 200
    assert paused_update.json()["auto_accept_delay_hours"] == 12
    assert requester_client.patch(
        f"/tasks/{task_id}",
        json={"reward": "3.00", "required_assignments": 1},
    ).status_code == 400

    resume_response = requester_client.patch(f"/campaigns/{campaign_id}/resume")
    assert resume_response.status_code == 200
    assert resume_response.json()["status"] == "active"
    assert resume_response.json()["locked_budget"] == "5.00"
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("5.00")
    assert wallet.locked_balance == Decimal("5.00")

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

    assert requester_client.delete(f"/tasks/{task_id}").status_code == 400
    assert requester_client.delete(f"/campaigns/{campaign_id}").status_code == 400
    end_response = requester_client.patch(f"/campaigns/{campaign_id}/end")
    assert end_response.status_code == 200
    assert end_response.json()["status"] == "finished"

    await db_session.refresh(assignment)
    assert assignment.task_id == UUID(task_id)
    assert assignment.status == TaskAssignmentStatus.EXPIRED
    assert requester_client.delete(f"/tasks/{task_id}").status_code == 400

    assert requester_client.delete(f"/campaigns/{campaign_id}").status_code == 400
    assert await db_session.get(Campaign, UUID(campaign_id)) is not None
    assert await db_session.get(TaskAssignment, assignment.id) is not None


@pytest.mark.asyncio
async def test_paused_task_can_be_ended_and_copied_without_old_assignments(
    requester_client,
    authenticated_client,
    requester_user,
    user,
    db_session,
    localstack,
):
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("10.00")
    db_session.add(wallet)
    await db_session.commit()

    campaign_response = requester_client.post("/campaigns", json=campaign_payload())
    campaign_id = campaign_response.json()["id"]
    source_payload = task_payload(
        campaign_id,
        required_assignments=1,
        task_content_type="image",
        task_answer_type="annotation",
    )
    source_payload["data_json"]["annotation_labels"] = ["object"]
    source_response = requester_client.post(
        "/tasks",
        json=source_payload,
    )
    spare_response = requester_client.post(
        "/tasks",
        json=task_payload(campaign_id, required_assignments=1),
    )
    assert source_response.status_code == 201
    assert spare_response.status_code == 201
    source_task_id = UUID(source_response.json()["id"])
    resource = ResourceFile(
        task_id=source_task_id,
        storage_path="tasks/copy-source-image.jpg",
        original_name="source.jpg",
        content_type="image/jpeg",
        size_bytes=1,
    )
    localstack.objects[resource.storage_path] = (b"source", "image/jpeg")
    db_session.add(resource)
    await db_session.commit()
    assert requester_client.patch(
        f"/campaigns/{campaign_id}/activate"
    ).status_code == 200
    old_assignment = TaskAssignment(
        task_id=source_task_id,
        worker_id=user.id,
        status=TaskAssignmentStatus.ACCEPTED,
    )
    db_session.add(old_assignment)
    await db_session.commit()
    await pay_the_worker(
        db_session,
        user.id,
        UUID(campaign_id),
        Decimal("2.50"),
        old_assignment.id,
    )
    assert requester_client.patch(f"/campaigns/{campaign_id}/pause").status_code == 200
    pending_upload = FileUploadSession(
        user_id=requester_user.id,
        client_upload_id=uuid4(),
        purpose="task_resource",
        task_id=source_task_id,
        storage_path="tasks/pending-source-upload.jpg",
        multipart_upload_id="pending-source-upload",
        original_name="pending.jpg",
        content_type="image/jpeg",
        size_bytes=1,
        part_size_bytes=5 * 1024 * 1024,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db_session.add(pending_upload)
    await db_session.commit()

    deactivate_response = requester_client.patch(
        f"/tasks/{source_task_id}/deactivate"
    )
    assert deactivate_response.status_code == 200
    assert deactivate_response.json()["active"] is False
    assert await db_session.get(FileUploadSession, pending_upload.id) is None

    clone_payload = task_payload(
        campaign_id,
        required_assignments=1,
        task_content_type="image",
        task_answer_type="annotation",
    )
    clone_payload["data_json"]["annotation_labels"] = ["object"]
    clone_payload["source_task_id"] = str(source_task_id)
    clone_response = requester_client.post("/tasks", json=clone_payload)
    assert clone_response.status_code == 201
    clone_task_id = clone_response.json()["id"]
    assert clone_response.json()["active"] is True
    clone_resources = (
        await db_session.exec(
            select(ResourceFile).where(ResourceFile.task_id == UUID(clone_task_id))
        )
    ).all()
    assert len(clone_resources) == 1
    assert clone_resources[0].storage_path == resource.storage_path

    assert requester_client.patch(f"/campaigns/{campaign_id}/resume").status_code == 200
    available_tasks = authenticated_client.get(
        f"/tasks?campaign_id={campaign_id}&available_only=true"
    ).json()["items"]
    available_task_ids = {task["id"] for task in available_tasks}
    assert str(source_task_id) not in available_task_ids
    assert clone_task_id in available_task_ids
    assert requester_client.post(
        "/task_assignments/reserve",
        json={"task_id": str(source_task_id)},
    ).status_code == 404

    clone_assignments = (
        await db_session.exec(
            select(TaskAssignment).where(TaskAssignment.task_id == UUID(clone_task_id))
        )
    ).all()
    assert clone_assignments == []


@pytest.mark.asyncio
async def test_ending_campaign_finishes_after_open_assignment_is_settled(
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
        json=task_payload(campaign_id, reward="2.50"),
    )
    task_id = UUID(task_response.json()["id"])
    assert requester_client.patch(
        f"/campaigns/{campaign_id}/activate"
    ).status_code == 200

    assignment = TaskAssignment(
        task_id=task_id,
        worker_id=user.id,
        status=TaskAssignmentStatus.RESERVED,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=20),
    )
    db_session.add(assignment)
    await db_session.commit()

    assert requester_client.patch(f"/campaigns/{campaign_id}/pause").status_code == 200
    end_response = requester_client.patch(f"/campaigns/{campaign_id}/end")
    assert end_response.status_code == 200
    assert end_response.json()["status"] == "ending"
    assert end_response.json()["ending_pending_assignments"] == 1

    assignment.status = TaskAssignmentStatus.REJECTED
    db_session.add(assignment)
    await release_assignment_reserve_if_campaign_stopped(
        db_session,
        assignment,
        TaskAssignmentStatus.RESERVED,
    )
    await db_session.commit()
    assert await advance_campaign_lifecycle(
        db_session,
        datetime.now(timezone.utc),
    ) == 1

    campaign = await db_session.get(Campaign, UUID(campaign_id))
    assert campaign is not None
    assert campaign.status == CampaignStatus.FINISHED
    assert campaign.completed_at is not None
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("10.00")
    assert wallet.locked_balance == Decimal("0.00")


@pytest.mark.asyncio
@pytest.mark.parametrize("initial_balance", ["5.00", "10.00"])
async def test_resume_reuses_reserved_budget_for_open_assignment(
    requester_client,
    requester_user,
    db_session,
    initial_balance,
):
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal(initial_balance)
    await db_session.commit()
    campaign_id = requester_client.post("/campaigns", json=campaign_payload()).json()["id"]
    task = requester_client.post(
        "/tasks", json=task_payload(campaign_id, reward="2.50", required_assignments=2)
    )
    assert task.status_code == 201
    assert requester_client.patch(f"/campaigns/{campaign_id}/activate").status_code == 200
    db_session.add(TaskAssignment(
        task_id=UUID(task.json()["id"]),
        worker_id=requester_user.id,
        status=TaskAssignmentStatus.RESERVED,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=20),
    ))
    await db_session.commit()
    assert requester_client.patch(f"/campaigns/{campaign_id}/pause").status_code == 200
    await db_session.refresh(wallet)
    assert wallet.locked_balance == Decimal("2.50")
    response = requester_client.patch(f"/campaigns/{campaign_id}/resume")
    assert response.status_code == 200
    assert Decimal(response.json()["locked_budget"]) == Decimal("5.00")
    await db_session.refresh(wallet)
    assert wallet.locked_balance == Decimal("5.00")
    assert wallet.available_balance == Decimal(initial_balance) - Decimal("5.00")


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
