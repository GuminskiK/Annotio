from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlmodel import select

from src.app.core.config import settings
from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignStatus,
)
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType, TaskContentType
from src.app.modules.tasks.services.upload.file_upload_worker import (
    cleanup_expired_uploads_once,
)
from src.app.modules.tasks.services.upload.upload_cleanup import delete_upload_sessions


async def create_campaign(db_session, requester_user: User) -> Campaign:
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Media test campaign",
        description="",
        auto_accept_delay_hours=48,
    )
    db_session.add(campaign)
    await db_session.commit()
    await db_session.refresh(campaign)
    return campaign


async def upload_file_via_multipart(
    client,
    db_session,
    storage,
    target: dict,
    filename: str,
    content_type: str,
    data: bytes,
) -> dict:
    client_upload_id = uuid4()
    response = client.post(
        "/uploads",
        json={
            "client_upload_id": str(client_upload_id),
            **target,
            "original_name": filename,
            "content_type": content_type,
            "size_bytes": len(data),
        },
    )
    assert response.status_code == 200
    upload = response.json()
    session_result = await db_session.exec(
        select(FileUploadSession).where(
            FileUploadSession.client_upload_id == client_upload_id
        )
    )
    stored_session = session_result.one()
    storage.add_uploaded_part(stored_session.multipart_upload_id, 1, data)
    completed = client.post(f"/uploads/{upload['id']}/complete")
    assert completed.status_code == 200
    return completed.json()


@pytest.mark.asyncio
async def test_upload_cleanup_targets_tasks_and_assignments(
    db_session, requester_user, user, localstack
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id, owner_id=requester_user.id,
        data_json={"instruction": "Test"}, reward=Decimal("1.00"),
    )
    other_task = Task(
        campaign_id=campaign.id, owner_id=requester_user.id,
        data_json={"instruction": "Other"}, reward=Decimal("1.00"),
    )
    db_session.add_all([task, other_task])
    await db_session.flush()
    assignment = TaskAssignment(task_id=task.id, worker_id=user.id)
    db_session.add(assignment)
    await db_session.flush()

    uploads = []
    for purpose, task_id, assignment_id in [
        ("task_resource", task.id, None),
        ("assignment_response", None, assignment.id),
        ("task_resource", other_task.id, None),
    ]:
        path = f"uploads/{uuid4()}"
        multipart_id = await localstack.create_multipart_upload(path, "text/plain")
        upload = FileUploadSession(
            user_id=requester_user.id, client_upload_id=uuid4(), purpose=purpose,
            task_id=task_id, assignment_id=assignment_id, storage_path=path,
            multipart_upload_id=multipart_id, original_name="test.txt",
            content_type="text/plain", size_bytes=1, part_size_bytes=5 * 1024 * 1024,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        uploads.append(upload)
    db_session.add_all(uploads)
    await db_session.flush()

    await delete_upload_sessions(db_session, [], [])
    await delete_upload_sessions(db_session, [task.id], [assignment.id])
    await db_session.flush()

    remaining = (await db_session.exec(select(FileUploadSession))).all()
    assert [upload.id for upload in remaining] == [uploads[2].id]
    assert uploads[0].multipart_upload_id not in localstack.multipart_uploads
    assert uploads[1].multipart_upload_id not in localstack.multipart_uploads
    assert uploads[2].multipart_upload_id in localstack.multipart_uploads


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
    campaign.status = CampaignStatus.ACTIVE
    db_session.add(campaign)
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
async def test_unlimited_task_is_hidden_while_reserved_and_available_after_submission(
    db_session,
    requester_user,
    user,
    authenticated_client,
):
    campaign = await create_campaign(db_session, requester_user)
    campaign.status = CampaignStatus.ACTIVE
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Repeat this task"},
        reward=Decimal("1.00"),
        required_assignments=3,
        max_assignments_per_worker=None,
    )
    db_session.add_all([campaign, task])
    await db_session.flush()
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.RESERVED,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    db_session.add(assignment)
    await db_session.commit()

    available = authenticated_client.get(
        f"/tasks?campaign_id={campaign.id}&available_only=true"
    )
    assert available.status_code == 200
    assert available.json()["total"] == 0

    assignment.status = TaskAssignmentStatus.SUBMITTED
    db_session.add(assignment)
    await db_session.commit()
    await db_session.refresh(assignment)
    assert assignment.status == TaskAssignmentStatus.SUBMITTED

    available = authenticated_client.get(
        f"/tasks?campaign_id={campaign.id}&available_only=true"
    )
    assert available.status_code == 200
    assert available.json()["total"] == 1
    assert available.json()["items"][0]["max_assignments_per_worker"] is None

    response = authenticated_client.post(
        "/task_assignments/reserve",
        json={"task_id": str(task.id)},
    )
    assert response.status_code == 201
    assert response.json()["id"] != str(assignment.id)


@pytest.mark.asyncio
async def test_available_tasks_exclude_tasks_owned_by_the_worker(
    db_session,
    requester_user,
    user,
    authenticated_client,
):
    campaign = await create_campaign(db_session, requester_user)
    campaign.status = CampaignStatus.ACTIVE
    task = Task(
        campaign_id=campaign.id,
        owner_id=user.id,
        data_json={"instruction": "A task I created"},
        reward=Decimal("1.00"),
        required_assignments=2,
    )
    db_session.add_all([campaign, task])
    await db_session.commit()

    response = authenticated_client.get(
        f"/tasks?campaign_id={campaign.id}&available_only=true"
    )

    assert response.status_code == 200
    assert response.json()["total"] == 0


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

    response_file = await upload_file_via_multipart(
        authenticated_client,
        db_session,
        localstack,
        {
            "purpose": "assignment_response",
            "assignment_id": str(assignment.id),
            "question_key": "answer",
        },
        "answer.png",
        "image/png",
        b"sample-image-bytes",
    )
    assert response_file["content_type"] == "image/png"

    response_file_path = response_file["url"].replace("/api", "", 1)
    worker_download = authenticated_client.get(
        response_file_path,
        follow_redirects=False,
    )
    assert worker_download.status_code == 307
    active_ttl = localstack.presigned_download_ttls[-1]
    assert active_ttl is not None
    assert 0 < active_ttl < settings.S3_PRESIGNED_URL_TTL_SECONDS
    assert active_ttl <= int(
        (assignment.expires_at - datetime.now(timezone.utc)).total_seconds()
    ) + 1

    submit_response = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={"answer": [response_file["file_id"]]},
    )
    assert submit_response.status_code == 200
    assert submit_response.json()["status"] == "SUBMITTED"
    ttl_count_after_active_request = len(localstack.presigned_download_ttls)
    worker_download = authenticated_client.get(
        response_file_path,
        follow_redirects=False,
    )
    assert worker_download.status_code == 404
    assert len(localstack.presigned_download_ttls) == ttl_count_after_active_request

    review_view = requester_client.get(
        f"/task_assignments/{assignment.id}/view"
    )
    assert review_view.status_code == 200
    assert review_view.json()["result_files"][0]["id"] == response_file["file_id"]

    download = requester_client.get(
        response_file_path,
        follow_redirects=False,
    )
    saved_file = await db_session.exec(select(AssignmentResponseFile))
    assert download.status_code == 307
    assert download.headers["location"] == (
        f"https://storage.local/{saved_file.one().storage_path}"
    )
    assert localstack.presigned_download_ttls[-1] is None

    saved_files = await db_session.exec(select(AssignmentResponseFile))
    assert len(saved_files.all()) == 1


@pytest.mark.asyncio
async def test_multipart_upload_resumes_parts_and_restricts_session_access(
    db_session,
    requester_user,
    user,
    requester_client,
    authenticated_client,
    localstack,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Upload an image"},
        reward=Decimal("1.00"),
        task_content_type=TaskContentType.IMAGE,
    )
    db_session.add(task)
    await db_session.commit()

    client_upload_id = uuid4()
    request_data = {
        "client_upload_id": str(client_upload_id),
        "purpose": "task_resource",
        "task_id": str(task.id),
        "original_name": "sample.png",
        "content_type": "image/png",
        "size_bytes": 6,
    }
    initial = requester_client.post("/uploads", json=request_data)
    assert initial.status_code == 200
    upload_id = initial.json()["id"]

    forbidden = authenticated_client.get(f"/uploads/{upload_id}")
    assert forbidden.status_code == 404

    part_urls = requester_client.post(
        f"/uploads/{upload_id}/part-urls", json={"part_numbers": [1]}
    )
    assert part_urls.status_code == 200
    assert part_urls.json()["parts"][0]["part_number"] == 1
    assert part_urls.json()["parts"][0]["url"].startswith("https://storage.local/")

    session_result = await db_session.exec(
        select(FileUploadSession).where(
            FileUploadSession.client_upload_id == client_upload_id
        )
    )
    stored_session = session_result.one()
    localstack.add_uploaded_part(stored_session.multipart_upload_id, 1, b"image!")

    resumed = requester_client.post("/uploads", json=request_data)
    assert resumed.status_code == 200
    assert resumed.json()["id"] == upload_id
    assert resumed.json()["uploaded_parts"] == [1]

    completed = requester_client.post(f"/uploads/{upload_id}/complete")
    assert completed.status_code == 200
    resource_result = await db_session.exec(
        select(ResourceFile).where(ResourceFile.task_id == task.id)
    )
    assert resource_result.one().size_bytes == 6


@pytest.mark.asyncio
async def test_multipart_upload_completion_rejects_missing_parts(
    db_session,
    requester_user,
    requester_client,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Upload an image"},
        reward=Decimal("1.00"),
        task_content_type=TaskContentType.IMAGE,
    )
    db_session.add(task)
    await db_session.commit()

    initial = requester_client.post(
        "/uploads",
        json={
            "client_upload_id": str(uuid4()),
            "purpose": "task_resource",
            "task_id": str(task.id),
            "original_name": "missing.png",
            "content_type": "image/png",
            "size_bytes": 6,
        },
    )
    assert initial.status_code == 200

    completed = requester_client.post(f"/uploads/{initial.json()['id']}/complete")
    assert completed.status_code == 400
    assert "missing" in completed.json()["detail"].lower()


@pytest.mark.asyncio
async def test_upload_worker_aborts_expired_multipart_sessions(
    db_session,
    requester_user,
    requester_client,
    localstack,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Upload an image"},
        reward=Decimal("1.00"),
        task_content_type=TaskContentType.IMAGE,
    )
    db_session.add(task)
    await db_session.flush()
    storage_path = f"tasks/{task.id}/expired.png"
    multipart_id = await localstack.create_multipart_upload(
        storage_path,
        "image/png",
    )
    upload = FileUploadSession(
        user_id=requester_user.id,
        client_upload_id=uuid4(),
        purpose="task_resource",
        task_id=task.id,
        storage_path=storage_path,
        multipart_upload_id=multipart_id,
        original_name="expired.png",
        content_type="image/png",
        size_bytes=6,
        part_size_bytes=16 * 1024 * 1024,
        status="pending",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    db_session.add(upload)
    await db_session.commit()

    cleaned_count = await cleanup_expired_uploads_once()

    assert cleaned_count == 1
    await db_session.refresh(upload)
    assert upload.status == "aborted"
    assert multipart_id not in localstack.multipart_uploads


@pytest.mark.asyncio
async def test_questionnaire_rejects_file_answers(
    db_session,
    requester_user,
    user,
    requester_client,
    authenticated_client,
):
    campaign = await create_campaign(db_session, requester_user)
    definition_response = requester_client.post(
        "/tasks",
        json={
            "campaign_id": str(campaign.id),
            "data_json": {
                "questions": [
                    {"id": "proof", "prompt": "Upload proof", "answer_type": "file"},
                ],
            },
            "reward": "1.00",
            "required_assignments": 1,
            "task_content_type": "questionnaire",
            "task_answer_type": "questionnaire",
        },
    )
    assert definition_response.status_code == 400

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
        task_content_type=TaskContentType.QUESTIONNAIRE,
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
        "/uploads",
        json={
            "client_upload_id": str(uuid4()),
            "purpose": "assignment_response",
            "assignment_id": str(assignment.id),
            "question_key": "proof",
            "original_name": "proof.pdf",
            "content_type": "application/pdf",
            "size_bytes": 11,
        },
    )
    assert upload_response.status_code == 400

    response = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={
            "answers": {
                "name": "Worker",
                "rating": "good",
                "proof": [],
            }
        },
    )

    assert response.status_code == 400
    saved_file = await db_session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.assignment_id == assignment.id
        )
    )
    assert saved_file.first() is None


@pytest.mark.asyncio
async def test_questionnaire_reference_media_belongs_to_each_question(
    db_session,
    requester_user,
    user,
    requester_client,
    authenticated_client,
    localstack,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={
            "questions": [
                {"id": "question", "prompt": "What is shown?", "answer_type": "text"},
                {"id": "second", "prompt": "What happens?", "answer_type": "text"},
                {"id": "third", "prompt": "Another question?", "answer_type": "text"},
            ],
        },
        reward=Decimal("1.00"),
        task_content_type=TaskContentType.QUESTIONNAIRE,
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

    first = await upload_file_via_multipart(
        requester_client,
        db_session,
        localstack,
        {"purpose": "task_resource", "task_id": str(task.id), "question_key": "question"},
        "reference.png",
        "image/png",
        b"image-content",
    )

    second = await upload_file_via_multipart(
        requester_client,
        db_session,
        localstack,
        {"purpose": "task_resource", "task_id": str(task.id), "question_key": "second"},
        "reference.mp4",
        "video/mp4",
        b"video-content",
    )

    second_upload = requester_client.post(
        "/uploads",
        json={
            "client_upload_id": str(uuid4()),
            "purpose": "task_resource",
            "task_id": str(task.id),
            "question_key": "question",
            "original_name": "second.png",
            "content_type": "image/png",
            "size_bytes": 13,
        },
    )
    assert second_upload.status_code == 400
    pending_request = {
        "purpose": "task_resource",
        "task_id": str(task.id),
        "question_key": "third",
        "original_name": "pending.png",
        "content_type": "image/png",
        "size_bytes": 13,
    }
    pending = requester_client.post(
        "/uploads", json={"client_upload_id": str(uuid4()), **pending_request}
    )
    assert pending.status_code == 200
    duplicate_pending = requester_client.post(
        "/uploads", json={"client_upload_id": str(uuid4()), **pending_request}
    )
    assert duplicate_pending.status_code == 400
    for question_key in [None, "missing"]:
        invalid = requester_client.post(
            "/uploads",
            json={
                "client_upload_id": str(uuid4()),
                "purpose": "task_resource",
                "task_id": str(task.id),
                "question_key": question_key,
                "original_name": "invalid.png",
                "content_type": "image/png",
                "size_bytes": 13,
            },
        )
        assert invalid.status_code == 400

    view = authenticated_client.get(
        f"/task_assignments/{assignment.id}/view"
    )
    assert view.status_code == 200
    assert view.json()["task_content_type"] == "questionnaire"
    resources = {resource["id"]: resource for resource in view.json()["resource_files"]}
    assert resources[first["file_id"]]["question_key"] == "question"
    assert resources[first["file_id"]]["content_type"] == "image/png"
    assert resources[second["file_id"]]["question_key"] == "second"
    assert resources[second["file_id"]]["content_type"] == "video/mp4"

    removed_question = requester_client.patch(
        f"/tasks/{task.id}",
        json={"data_json": {"questions": [task.data_json["questions"][0]]}},
    )
    assert removed_question.status_code == 400

    clone = requester_client.post(
        "/tasks",
        json={
            "campaign_id": str(campaign.id),
            "source_task_id": str(task.id),
            "source_resource_ids": [first["file_id"]],
            "data_json": task.data_json,
            "reward": "1.00",
            "task_content_type": "questionnaire",
            "task_answer_type": "questionnaire",
        },
    )
    assert clone.status_code == 201
    copied = requester_client.get(f"/tasks/{clone.json()['id']}/resources")
    assert copied.status_code == 200
    assert len(copied.json()) == 1
    assert copied.json()[0]["question_key"] == "question"
    assert copied.json()[0]["id"] != first["file_id"]
    await upload_file_via_multipart(
        requester_client,
        db_session,
        localstack,
        {
            "purpose": "task_resource",
            "task_id": clone.json()["id"],
            "question_key": "second",
        },
        "replacement.png",
        "image/png",
        b"replacement",
    )
    copied = requester_client.get(f"/tasks/{clone.json()['id']}/resources")
    assert {resource["question_key"] for resource in copied.json()} == {
        "question", "second"
    }

    invalid_clone = requester_client.post(
        "/tasks",
        json={
            "campaign_id": str(campaign.id),
            "source_task_id": str(task.id),
            "source_resource_ids": [str(uuid4())],
            "data_json": task.data_json,
            "reward": "1.00",
            "task_content_type": "questionnaire",
            "task_answer_type": "questionnaire",
        },
    )
    assert invalid_clone.status_code == 400

    upload = (await db_session.exec(
        select(FileUploadSession).where(
            FileUploadSession.task_id == task.id,
            FileUploadSession.question_key == "question",
        )
    )).one()
    retry = requester_client.post(f"/uploads/{upload.id}/complete")
    assert retry.status_code == 200
    assert retry.json()["file_id"] == first["file_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content_type", "answer_type"),
    [
        ("questionnaire", "text"),
        ("image", "questionnaire"),
    ],
)
async def test_questionnaire_content_and_response_types_must_match(
    requester_client,
    requester_user,
    db_session,
    content_type,
    answer_type,
):
    campaign = await create_campaign(db_session, requester_user)
    response = requester_client.post(
        "/tasks",
        json={
            "campaign_id": str(campaign.id),
            "reward": "1.00",
            "task_content_type": content_type,
            "task_answer_type": answer_type,
            "data_json": {
                "questions": [
                    {"id": "q1", "prompt": "Question", "answer_type": "text"},
                ],
            },
        },
    )
    assert response.status_code == 400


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
        json={
            "campaign_id": str(campaign.id),
            "reward": "1.00",
            "time_limit_minutes": 30,
            "required_assignments": 1,
            "max_assignments_per_worker": 1,
            "task_content_type": "image",
            "task_answer_type": "text",
            "data_json": {
                "instruction": "Describe this image",
                "options": [],
            },
            "file_count": 2,
        },
    )

    assert response.status_code == 201
    created_tasks = response.json()
    assert len(created_tasks) == 2
    resources = await db_session.exec(select(ResourceFile))
    saved_resources = resources.all()
    assert saved_resources == []
    for task, file_name, data in zip(
        created_tasks,
        ("one.png", "two.png"),
        (b"image-one", b"image-two"),
    ):
        await upload_file_via_multipart(
            requester_client,
            db_session,
            localstack,
            {"purpose": "task_resource", "task_id": task["id"]},
            file_name,
            "image/png",
            data,
        )

    resources = await db_session.exec(select(ResourceFile))
    saved_resources = resources.all()
    assert len(saved_resources) == 2
    assert {resource.size_bytes for resource in saved_resources} == {
        len(b"image-one"),
        len(b"image-two"),
    }
    assert {str(resource.task_id) for resource in saved_resources} == {
        task["id"] for task in created_tasks
    }


@pytest.mark.asyncio
async def test_annotation_answer_is_validated_and_visible_to_auditor(
    db_session,
    requester_user,
    user,
    requester_client,
    authenticated_client,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={
            "instruction": "Mark each person",
            "annotation_labels": ["Person", "Vehicle"],
        },
        reward=Decimal("1.00"),
        task_content_type=TaskContentType.IMAGE,
        task_answer_type=TaskAnswerType.ANNOTATION,
    )
    db_session.add(task)
    await db_session.flush()
    resource = ResourceFile(
        task_id=task.id,
        storage_path=f"tasks/{task.id}/image.png",
        original_name="image.png",
        size_bytes=128,
    )
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.RESERVED,
    )
    db_session.add_all([resource, assignment])
    await db_session.commit()
    await db_session.refresh(resource)
    await db_session.refresh(assignment)

    annotation = {
        "version": 1,
        "items": [
            {
                "id": str(uuid4()),
                "resource_id": str(resource.id),
                "kind": "image_box",
                "label": "Person",
                "box": {"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4},
            }
        ],
    }
    submitted = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={"annotation": annotation},
    )

    assert submitted.status_code == 200
    assert submitted.json()["status"] == "SUBMITTED"
    review_view = requester_client.get(
        f"/task_assignments/{assignment.id}/view"
    )
    assert review_view.status_code == 200
    assert review_view.json()["result_data_json"]["annotation"] == annotation


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content_type", "kind", "annotation_fields"),
    [
        (
            TaskContentType.AUDIO,
            "audio_region",
            {"start_seconds": 1.0, "end_seconds": 2.5},
        ),
        (
            TaskContentType.VIDEO,
            "video_track",
            {
                "interpolation": "linear",
                "end_seconds": 4.0,
                "keyframes": [
                    {
                        "time_seconds": 0.5,
                        "box": {"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4},
                    },
                    {
                        "time_seconds": 2.0,
                        "box": {"x": 0.2, "y": 0.3, "width": 0.3, "height": 0.4},
                    },
                ],
            },
        ),
    ],
)
async def test_time_based_annotation_answers_can_be_submitted(
    db_session,
    requester_user,
    user,
    authenticated_client,
    content_type,
    kind,
    annotation_fields,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Label the media", "annotation_labels": ["Event"]},
        reward=Decimal("1.00"),
        task_content_type=content_type,
        task_answer_type=TaskAnswerType.ANNOTATION,
    )
    db_session.add(task)
    await db_session.flush()
    resource = ResourceFile(
        task_id=task.id,
        storage_path=f"tasks/{task.id}/media",
        original_name="media",
        size_bytes=128,
    )
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.RESERVED,
    )
    db_session.add_all([resource, assignment])
    await db_session.commit()
    await db_session.refresh(resource)
    await db_session.refresh(assignment)

    item = {
        "id": str(uuid4()),
        "resource_id": str(resource.id),
        "kind": kind,
        "label": "Event",
        **annotation_fields,
    }
    response = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={"annotation": {"version": 1, "items": [item]}},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "SUBMITTED"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("label", "box"),
    [
        ("Unknown", {"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4}),
        ("Person", {"x": 0.8, "y": 0.2, "width": 0.3, "height": 0.4}),
    ],
)
async def test_annotation_answer_rejects_unknown_labels_and_out_of_bounds_boxes(
    db_session,
    requester_user,
    user,
    authenticated_client,
    label,
    box,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={
            "instruction": "Mark each person",
            "annotation_labels": ["Person"],
        },
        reward=Decimal("1.00"),
        task_content_type=TaskContentType.IMAGE,
        task_answer_type=TaskAnswerType.ANNOTATION,
    )
    db_session.add(task)
    await db_session.flush()
    resource = ResourceFile(
        task_id=task.id,
        storage_path=f"tasks/{task.id}/image.png",
        original_name="image.png",
        size_bytes=128,
    )
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.RESERVED,
    )
    db_session.add_all([resource, assignment])
    await db_session.commit()
    await db_session.refresh(resource)
    await db_session.refresh(assignment)

    response = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={
            "annotation": {
                "version": 1,
                "items": [
                    {
                        "id": str(uuid4()),
                        "resource_id": str(resource.id),
                        "kind": "image_box",
                        "label": label,
                        "box": box,
                    }
                ],
            }
        },
    )

    assert response.status_code == 400
    await db_session.refresh(assignment)
    assert assignment.status == TaskAssignmentStatus.RESERVED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content_type", "labels"),
    [("text", ["Person"]), ("image", [])],
)
async def test_annotation_task_requires_media_and_labels(
    requester_client,
    requester_user,
    db_session,
    content_type,
    labels,
):
    campaign = await create_campaign(db_session, requester_user)

    response = requester_client.post(
        "/tasks",
        json={
            "campaign_id": str(campaign.id),
            "reward": "1.00",
            "task_content_type": content_type,
            "task_answer_type": "annotation",
            "data_json": {
                "instruction": "Annotate the media",
                "annotation_labels": labels,
            },
        },
    )

    assert response.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content_type", "answer_type", "expected_status"),
    [
        ("image", "box_annotation", 201),
        ("video", "box_annotation", 201),
        ("audio", "box_annotation", 400),
        ("audio", "range_annotation", 201),
        ("video", "range_annotation", 201),
        ("image", "range_annotation", 400),
        ("text", "box_annotation", 400),
        ("text", "range_annotation", 400),
    ],
)
async def test_annotation_response_type_matches_content(
    requester_client, requester_user, db_session, content_type, answer_type, expected_status,
):
    campaign = await create_campaign(db_session, requester_user)
    response = requester_client.post(
        "/tasks",
        json={
            "campaign_id": str(campaign.id),
            "reward": "1.00",
            "task_content_type": content_type,
            "task_answer_type": answer_type,
            "data_json": {
                "instruction": "Annotate the media",
                "annotation_labels": ["Speech"],
            },
        },
    )
    assert response.status_code == expected_status


@pytest.mark.asyncio
@pytest.mark.parametrize("content_type,kind", [
    (TaskContentType.AUDIO, "audio_region"),
    (TaskContentType.VIDEO, "video_region"),
])
async def test_range_annotation_text_is_saved_and_visible_to_reviewer(
    db_session, requester_user, user, requester_client, authenticated_client,
    content_type, kind,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id, owner_id=requester_user.id,
        data_json={"instruction": "Transcribe", "annotation_labels": ["Speech"]},
        reward=Decimal("1.00"), task_content_type=content_type,
        task_answer_type=TaskAnswerType.RANGE_ANNOTATION,
    )
    db_session.add(task)
    await db_session.flush()
    resource = ResourceFile(task_id=task.id, storage_path="media", original_name="media", size_bytes=1)
    assignment = TaskAssignment(task_id=task.id, worker_id=user.id, status=TaskAssignmentStatus.RESERVED)
    db_session.add_all([resource, assignment])
    await db_session.commit()
    item = {
        "id": str(uuid4()), "resource_id": str(resource.id), "kind": kind, "label": "Speech",
        "start_seconds": 1.0, "end_seconds": 2.5, "text": "Hello, world!",
    }
    annotation = {"version": 1, "items": [item]}
    draft = authenticated_client.put(
        f"/task_assignments/{assignment.id}/draft", json={"draft_data_json": {"annotation": annotation}},
    )
    assert draft.status_code == 200
    view = authenticated_client.get(f"/task_assignments/{assignment.id}/view")
    assert view.json()["draft_data_json"]["annotation"] == annotation
    invalid = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={"annotation": {"version": 1, "items": [{**item, "text": 42}]}},
    )
    assert invalid.status_code == 400
    submitted = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}", json={"annotation": annotation},
    )
    assert submitted.status_code == 200
    review = requester_client.get(f"/task_assignments/{assignment.id}/view")
    assert review.json()["result_data_json"]["annotation"] == annotation


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer_type", "incorrect_kind", "fields"),
    [
        (TaskAnswerType.BOX_ANNOTATION, "video_region", {"start_seconds": 1, "end_seconds": 2}),
        (TaskAnswerType.RANGE_ANNOTATION, "video_track", {
            "interpolation": "hold", "end_seconds": 2,
            "keyframes": [{"time_seconds": 1, "box": {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2}}],
        }),
    ],
)
async def test_video_annotation_rejects_other_response_kind(
    db_session, requester_user, user, authenticated_client, answer_type, incorrect_kind, fields,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id, owner_id=requester_user.id,
        data_json={"instruction": "Annotate", "annotation_labels": ["Event"]},
        reward=Decimal("1.00"), task_content_type=TaskContentType.VIDEO,
        task_answer_type=answer_type,
    )
    db_session.add(task)
    await db_session.flush()
    resource = ResourceFile(task_id=task.id, storage_path="video", original_name="video", size_bytes=1)
    assignment = TaskAssignment(task_id=task.id, worker_id=user.id, status=TaskAssignmentStatus.RESERVED)
    db_session.add_all([resource, assignment])
    await db_session.commit()
    response = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={"annotation": {"version": 1, "items": [{
            "id": str(uuid4()), "resource_id": str(resource.id),
            "kind": incorrect_kind, "label": "Event", **fields,
        }]}},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content_type", "answer_type", "kind", "fields"),
    [
        (TaskContentType.IMAGE, TaskAnswerType.BOX_ANNOTATION, "image_box", {
            "box": {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2},
        }),
        (TaskContentType.VIDEO, TaskAnswerType.BOX_ANNOTATION, "video_track", {
            "interpolation": "hold", "end_seconds": 2,
            "keyframes": [{"time_seconds": 1, "box": {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2}}],
        }),
        (TaskContentType.VIDEO, TaskAnswerType.RANGE_ANNOTATION, "video_region", {
            "start_seconds": 1, "end_seconds": 2,
        }),
    ],
)
async def test_new_annotation_types_accept_matching_items(
    db_session, requester_user, user, authenticated_client, content_type, answer_type, kind, fields,
):
    campaign = await create_campaign(db_session, requester_user)
    task = Task(
        campaign_id=campaign.id, owner_id=requester_user.id,
        data_json={"instruction": "Annotate", "annotation_labels": ["Event"]},
        reward=Decimal("1.00"), task_content_type=content_type, task_answer_type=answer_type,
    )
    db_session.add(task)
    await db_session.flush()
    resource = ResourceFile(task_id=task.id, storage_path="media", original_name="media", size_bytes=1)
    assignment = TaskAssignment(task_id=task.id, worker_id=user.id, status=TaskAssignmentStatus.RESERVED)
    db_session.add_all([resource, assignment])
    await db_session.commit()
    response = authenticated_client.post(
        f"/task_assignments/submit/{assignment.id}",
        json={"annotation": {"version": 1, "items": [{
            "id": str(uuid4()), "resource_id": str(resource.id),
            "kind": kind, "label": "Event", **fields,
        }]}},
    )
    assert response.status_code == 200
