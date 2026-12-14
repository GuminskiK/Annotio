import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from typing import Any
from uuid import UUID
from zipfile import ZipFile

import pytest

from src.app.core.storage import object_storage
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.ExportJob import ExportJob
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
    TaskAnswerType,
    TaskContentType,
)
from src.app.modules.tasks.services.export_jobs import (
    cleanup_expired_export_archives,
    process_next_export_job,
)


@pytest.mark.asyncio
async def test_json_and_zip_exports_track_downloads_and_exclude_input_files(
    db_session,
    requester_user,
    user,
    requester_client,
    localstack,
):
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Export campaign",
        description="",
    )
    db_session.add(campaign)
    await db_session.flush()
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Answer the question"},
        reward=Decimal("1.00"),
        required_assignments=1,
        task_answer_type=TaskAnswerType.FILE,
    )
    db_session.add(task)
    await db_session.flush()
    first = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.ACCEPTED,
        result_data_json={"answer": ["file-1"]},
    )
    db_session.add(first)
    await db_session.flush()
    first_file = AssignmentResponseFile(
        assignment_id=first.id,
        storage_path="responses/answer-1.png",
        question_key="answer",
        original_name="answer-1.png",
        content_type="image/png",
        size_bytes=8,
    )
    input_file = ResourceFile(
        task_id=task.id,
        storage_path="inputs/prompt.png",
        original_name="prompt.png",
        content_type="image/png",
        size_bytes=5,
    )
    db_session.add(first_file)
    db_session.add(input_file)
    localstack.objects[first_file.storage_path] = (b"answer-1", "image/png")
    localstack.objects[input_file.storage_path] = (b"input", "image/png")
    await db_session.commit()

    first_json = requester_client.get(f"/export/task/{task.id}?new_only=true")
    assert first_json.status_code == 200
    assert first_json.json()["instruction"] == "Answer the question"
    assert len(first_json.json()["results"]) == 1
    assert first_json.json()["files"][0]["original_name"] == "answer-1.png"
    await db_session.refresh(first)
    assert first.downloaded is True

    second = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.ACCEPTED,
        result_data_json={"answer": ["file-2"]},
    )
    db_session.add(second)
    await db_session.flush()
    second_file = AssignmentResponseFile(
        assignment_id=second.id,
        storage_path="responses/answer-2.png",
        question_key="answer",
        original_name="answer-2.png",
        content_type="image/png",
        size_bytes=8,
    )
    db_session.add(second_file)
    localstack.objects[second_file.storage_path] = (b"answer-2", "image/png")
    await db_session.commit()

    new_json = requester_client.get(f"/export/task/{task.id}?new_only=true")
    assert new_json.status_code == 200
    assert len(new_json.json()["results"]) == 1
    assert new_json.json()["results"][0]["answer"] == ["file-2"]
    await db_session.refresh(second)
    assert second.downloaded is True

    created_job = requester_client.post(
        f"/export/task/{task.id}/zip",
        json={"new_only": False},
    )
    assert created_job.status_code == 202
    job_id = created_job.json()["id"]
    assert await process_next_export_job() is True

    job = await db_session.get(ExportJob, UUID(job_id))
    assert job is not None
    assert job.status == "READY"
    assert job.expires_at is not None

    downloaded = requester_client.get(f"/export/jobs/{job_id}/download")
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(downloaded.content)) as archive:
        names = archive.namelist()
        assert "manifest.json" in names
        assert all("prompt.png" not in name for name in names)
        assert len(names) == 3
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["instruction"] == "Answer the question"
        assert len(manifest["results"]) == 2
        assert len(manifest["files"]) == 2

    await db_session.refresh(job)
    await db_session.refresh(first)
    await db_session.refresh(second)
    assert job.status == "DOWNLOADED"
    assert job.storage_path is None
    assert first.downloaded is True
    assert second.downloaded is True
    assert "exports/" not in " ".join(localstack.objects)


@pytest.mark.asyncio
async def test_questionnaire_export_pairs_answers_in_question_order(
    db_session,
    requester_user,
    user,
    requester_client,
):
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Questionnaire export",
        description="",
    )
    db_session.add(campaign)
    await db_session.flush()
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={
            "questions": [
                {"id": "first", "prompt": "First question?", "answer_type": "text"},
                {"id": "second", "prompt": "Second question?", "answer_type": "text"},
            ],
        },
        reward=Decimal("1.00"),
        required_assignments=1,
        task_answer_type=TaskAnswerType.QUESTIONNAIRE,
        task_content_type=TaskContentType.QUESTIONNAIRE,
    )
    db_session.add(task)
    await db_session.flush()
    db_session.add(
        TaskAssignment(
            task_id=task.id,
            worker_id=user.id,
            status=TaskAssignmentStatus.ACCEPTED,
            result_data_json={"answers": {"second": "B", "first": "A"}},
        )
    )
    await db_session.commit()

    response = requester_client.get(f"/export/task/{task.id}")
    assert response.status_code == 200
    payload = response.json()
    assert payload["instruction"] == [
        {"question_id": "first", "text": "First question?"},
        {"question_id": "second", "text": "Second question?"},
    ]
    assert payload["results"][0]["answers"] == [
        {"question_id": "first", "question": "First question?", "answer": "A"},
        {"question_id": "second", "question": "Second question?", "answer": "B"},
    ]


@pytest.mark.asyncio
async def test_export_archive_expires_and_is_removed(
    db_session,
    requester_user,
    user,
    requester_client,
    localstack,
):
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Expiring export",
        description="",
    )
    db_session.add(campaign)
    await db_session.flush()
    task = Task(
        campaign_id=campaign.id,
        owner_id=requester_user.id,
        data_json={"instruction": "Answer"},
        reward=Decimal("1.00"),
        required_assignments=1,
    )
    db_session.add(task)
    await db_session.flush()
    db_session.add(
        TaskAssignment(
            task_id=task.id,
            worker_id=user.id,
            status=TaskAssignmentStatus.ACCEPTED,
            result_data_json={"answer": "Done"},
        )
    )
    await db_session.commit()
    created = requester_client.post(
        f"/export/task/{task.id}/zip",
        json={"new_only": False},
    )
    assert created.status_code == 202
    job_id = UUID(created.json()["id"])
    await process_next_export_job()
    job = await db_session.get(ExportJob, job_id)
    assert job is not None and job.storage_path is not None
    stored_path = job.storage_path
    assert job.expires_at is not None
    assert job.expires_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)

    job.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.add(job)
    await db_session.commit()
    await cleanup_expired_export_archives()

    await db_session.refresh(job)
    assert job.status == "EXPIRED"
    assert job.storage_path is None
    assert stored_path not in localstack.objects


def test_s3_zip_writer_streams_members_into_multipart_upload(monkeypatch):
    class MultipartClient:
        def __init__(self) -> None:
            self.sources = {"answer-object": b"answer-bytes"}
            self.parts: dict[int, bytes] = {}
            self.archive: bytes | None = None

        def create_multipart_upload(self, **_: Any) -> dict[str, str]:
            return {"UploadId": "upload-1"}

        def get_object(self, *, Key: str, **_: Any) -> dict[str, BytesIO]:
            return {"Body": BytesIO(self.sources[Key])}

        def upload_part(
            self,
            *,
            PartNumber: int,
            Body: bytes,
            **_: Any,
        ) -> dict[str, str]:
            self.parts[PartNumber] = Body
            return {"ETag": f"part-{PartNumber}"}

        def complete_multipart_upload(
            self,
            *,
            MultipartUpload: dict[str, list[dict[str, Any]]],
            **_: Any,
        ) -> None:
            self.archive = b"".join(
                self.parts[part["PartNumber"]] for part in MultipartUpload["Parts"]
            )

        def abort_multipart_upload(self, **_: Any) -> None:
            self.parts.clear()

    client = MultipartClient()
    monkeypatch.setattr(object_storage, "client", client)
    size = object_storage._create_zip_archive_sync(
        "exports/test.zip",
        {"instruction": "Do the task", "results": []},
        [
            {
                "storage_path": "answer-object",
                "archive_path": "files/answer.png",
                "size_bytes": len(b"answer-bytes"),
            }
        ],
        None,
    )

    assert client.archive is not None
    assert size == len(client.archive)
    with ZipFile(BytesIO(client.archive)) as archive:
        assert archive.read("files/answer.png") == b"answer-bytes"
        assert b"Do the task" in archive.read("manifest.json")
