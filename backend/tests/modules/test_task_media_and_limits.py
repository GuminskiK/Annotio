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
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType


async def create_campaign(db_session, requester_user: User) -> Campaign:
    campaign = Campaign(
        client_id=requester_user.id,
        title="Media test campaign",
        description="",
        acceptance_strategy=AcceptanceStrategy.AUTO_ACCEPT,
    )
    db_session.add(campaign)
    await db_session.commit()
    await db_session.refresh(campaign)
    return campaign


@pytest.mark.asyncio
async def test_worker_limit_blocks_a_second_assignment_after_completion(
    db_session,
    requester_user,
    user,
    authenticated_client,
):
    campaign = await create_campaign(db_session, requester_user)
    campaign.status = CampaignStatus.ACTIVE
    db_session.add(campaign)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Do this once"},
        reward=Decimal("1.00"),
        required_assignments=3,
        max_assignments_per_worker=1,
    )
    db_session.add(task)
    await db_session.flush()
    db_session.add(
        TaskAssignment(
            task_id=task.id,
            worker_id=user.id,
            status=TaskAssignmentStatus.ACCEPTED,
        )
    )
    await db_session.commit()

    response = authenticated_client.post(
        "/task_assignments/reserve",
        json={"task_id": str(task.id)},
    )

    assert response.status_code == 400
    assert "execution limit" in response.json()["detail"]
    available_tasks = authenticated_client.get(
        f"/tasks?campaign_id={task.campaign_id}&available_only=true"
    )
    assert available_tasks.status_code == 200
    assert available_tasks.json()["total"] == 0


@pytest.mark.asyncio
async def test_expired_reservation_does_not_consume_worker_execution_limit(
    db_session,
    requester_user,
    user,
    authenticated_client,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Retry after expiration"},
        reward=Decimal("1.00"),
        required_assignments=2,
        max_assignments_per_worker=1,
    )
    db_session.add(task)
    await db_session.flush()
    db_session.add(
        TaskAssignment(
            task_id=task.id,
            worker_id=user.id,
            status=TaskAssignmentStatus.RESERVED,
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )
    await db_session.commit()

    response = authenticated_client.post(
        "/task_assignments/reserve",
        json={"task_id": str(task.id)},
    )

    assert response.status_code == 201
    assert response.json()["task_id"] == str(task.id)


@pytest.mark.asyncio
async def test_file_answer_is_submitted_and_available_to_reviewer(
    db_session,
    requester_user,
    user,
    authenticated_client,
    requester_client,
    localstack,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Upload a photo"},
        reward=Decimal("1.00"),
        task_answer_type=TaskAnswerType.FILE,
    )
    db_session.add(task)
    await db_session.flush()
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.RESERVED,
    )
    db_session.add(assignment)
    await db_session.commit()
    await db_session.refresh(assignment)

    upload_response = authenticated_client.post(
        f"/task_assignments/{assignment.id}/response-files",
        data={"question_key": "answer"},
        files={"file": ("answer.png", b"sample-image-bytes", "image/png")},
    )
    assert upload_response.status_code == 200
    response_file = upload_response.json()
    assert response_file["content_type"] == "image/png"

    submit_response = authenticated_client.post(
        f"/task_assignments/submit/{assignment.token}",
        json={"answer": [response_file["id"]]},
    )
    assert submit_response.status_code == 200
    assert submit_response.json()["status"] == "SUBMITTED"

    review_view = requester_client.get(
        f"/task_assignments/{assignment.id}/view"
    )
    assert review_view.status_code == 200
    assert review_view.json()["result_files"][0]["id"] == response_file["id"]

    download = requester_client.get(response_file["url"].replace("/api", "", 1))
    assert download.status_code == 200
    assert download.content == b"sample-image-bytes"
    assert download.headers["content-type"] == "image/png"

    saved_files = await db_session.exec(select(AssignmentResponseFile))
    assert len(saved_files.all()) == 1


@pytest.mark.asyncio
async def test_questionnaire_validates_answers_and_file_uploads_per_question(
    db_session,
    requester_user,
    user,
    authenticated_client,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={
            "instruction": "Answer all blocks",
            "questions": [
                {"id": "name", "prompt": "Name", "answer_type": "text"},
                {
                    "id": "rating",
                    "prompt": "Rating",
                    "answer_type": "single_choice",
                    "options": ["good", "bad"],
                },
                {"id": "proof", "prompt": "Upload proof", "answer_type": "file"},
            ],
        },
        reward=Decimal("1.00"),
        task_answer_type=TaskAnswerType.QUESTIONNAIRE,
    )
    db_session.add(task)
    await db_session.flush()
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.RESERVED,
    )
    db_session.add(assignment)
    await db_session.commit()
    await db_session.refresh(assignment)

    upload_response = authenticated_client.post(
        f"/task_assignments/{assignment.id}/response-files",
        data={"question_key": "proof"},
        files={"file": ("proof.pdf", b"pdf-content", "application/pdf")},
    )
    assert upload_response.status_code == 200

    response = authenticated_client.post(
        f"/task_assignments/submit/{assignment.token}",
        json={
            "answers": {
                "name": "Worker",
                "rating": "good",
                "proof": [upload_response.json()["id"]],
            }
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "SUBMITTED"
    saved_file = await db_session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.assignment_id == assignment.id
        )
    )
    assert saved_file.one().question_key == "proof"


@pytest.mark.asyncio
async def test_bulk_task_creation_pairs_one_uploaded_file_with_each_task(
    requester_client,
    requester_user,
    db_session,
    localstack,
):
    campaign = await create_campaign(db_session, requester_user)

    response = requester_client.post(
        "/tasks/bulk",
        data={
            "campaign_id": str(campaign.id),
            "reward": "1.00",
            "time_limit_minutes": "30",
            "required_assignments": "1",
            "max_assignments_per_worker": "1",
            "unlimited_worker_assignments": "false",
            "task_content_type": "image",
            "task_answer_type": "text",
            "instruction": "Describe this image",
            "options": "",
        },
        files=[
            ("files", ("one.png", b"image-one", "image/png")),
            ("files", ("two.png", b"image-two", "image/png")),
        ],
    )

    assert response.status_code == 201
    created_tasks = response.json()
    assert len(created_tasks) == 2
    resources = await db_session.exec(select(ResourceFile))
    saved_resources = resources.all()
    assert len(saved_resources) == 2
    assert {str(resource.task_id) for resource in saved_resources} == {
        task["id"] for task in created_tasks
    }
