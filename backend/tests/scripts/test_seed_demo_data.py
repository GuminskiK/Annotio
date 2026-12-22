import subprocess
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlmodel import col, select

import scripts.seed_demo_data as demo_seed
from scripts.seed_demo_data import _demo_id, seed_demo_data
from src.app.modules.audit.models.Dispute import Dispute
from src.app.modules.audit.services.ranking_service import fetch_ranking
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.finance.models.Transaction import Transaction
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.monitoring.services.privacy_monitoring import (
    fetch_privacy_monitoring,
)
from src.app.modules.monitoring.services.privacy_worker import (
    anonymize_due_accounts,
    purge_due_campaign_tasks,
)
from src.app.modules.notifications.models.Notifications import Notification
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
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


def test_demo_seed_imports_user_relationship_models_in_standalone_process():
    project_dir = Path(__file__).resolve().parents[2]
    code = (
        "from scripts import seed_demo_data; "
        "from src.app.modules.auth.models.Users import User; "
        "User(username='demo_test', email='demo_test@example.com', "
        "hashed_password='hash', email_blind_index='index')"
    )
    subprocess.run(
        [sys.executable, "-c", code],
        cwd=project_dir,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.mark.asyncio
async def test_demo_seed_is_repeatable_without_resetting_wallets(
    db_session,
    localstack,
    tmp_path,
):
    media_dir = tmp_path / "demo_media"
    media_dir.mkdir()
    await seed_demo_data(
        db_session,
        "TestDemoPassword123!",
        media_dir=media_dir,
    )
    await db_session.commit()

    requester_result = await db_session.exec(
        select(User).where(User.username == "annotio_demo_requester")
    )
    requester = requester_result.one()
    wallet = await db_session.get(Wallet, requester.id)
    assert wallet is not None
    assert wallet.available_balance == Decimal("100.00")
    assert wallet.locked_balance == Decimal("7.50")
    assert await db_session.get(Task, _demo_id("task/questionnaire")) is not None
    assert await db_session.get(Task, _demo_id("task/image")) is None
    wallet.available_balance += Decimal("8.00")
    await db_session.commit()

    for filename, content in (
        ("image.jpg", b"horses-image"),
        ("sound.wav", b"audio-recording"),
        ("samochod.mp4", b"car-video"),
    ):
        (media_dir / filename).write_bytes(content)

    await seed_demo_data(
        db_session, "TestDemoPassword123!", media_dir=media_dir
    )
    await db_session.commit()

    assert wallet.available_balance == Decimal("100.00")
    assert wallet.locked_balance == Decimal("15.50")
    wallet.available_balance += Decimal("7.00")
    await db_session.commit()

    await seed_demo_data(
        db_session,
        "DifferentPassword123!",
        media_dir=media_dir,
    )
    await db_session.commit()

    assert wallet.available_balance == Decimal("107.00")
    assert wallet.locked_balance == Decimal("15.50")
    assert len((await db_session.exec(select(User))).all()) == 6
    auditor_result = await db_session.exec(
        select(User).where(User.username == "annotio_demo_auditor")
    )
    auditor = auditor_result.one()
    assert Role.AUDITOR in auditor.roles
    auditor_wallet = await db_session.get(Wallet, auditor.id)
    assert auditor_wallet is not None
    assert auditor_wallet.available_balance == Decimal("21.00")

    campaigns = (await db_session.exec(select(Campaign))).all()
    assert len(campaigns) == 4
    assert {campaign.status for campaign in campaigns} == {
        CampaignStatus.ACTIVE,
        CampaignStatus.DRAFT,
        CampaignStatus.FINISHED,
    }
    tasks = (await db_session.exec(select(Task))).all()
    assert len(tasks) >= 28
    assert {task.task_answer_type for task in tasks} == {
        TaskAnswerType.TEXT,
        TaskAnswerType.SINGLE_CHOICE,
        TaskAnswerType.MULTIPLE_CHOICE,
        TaskAnswerType.FILE,
        TaskAnswerType.QUESTIONNAIRE,
        TaskAnswerType.BOX_ANNOTATION,
        TaskAnswerType.RANGE_ANNOTATION,
    }
    active_campaign = await db_session.get(Campaign, _demo_id("campaign/active"))
    assert active_campaign is not None
    active_tasks = {task.id: task for task in tasks if task.campaign_id == active_campaign.id}
    expected_media_tasks = {
        "questionnaire": (
            TaskContentType.QUESTIONNAIRE,
            TaskAnswerType.QUESTIONNAIRE,
        ),
        "questionnaire-photo": (
            TaskContentType.QUESTIONNAIRE,
            TaskAnswerType.QUESTIONNAIRE,
        ),
        "image": (TaskContentType.IMAGE, TaskAnswerType.TEXT),
        "audio": (TaskContentType.AUDIO, TaskAnswerType.TEXT),
        "video": (TaskContentType.VIDEO, TaskAnswerType.TEXT),
        "annotation-image-box": (TaskContentType.IMAGE, TaskAnswerType.BOX_ANNOTATION),
        "annotation-audio-range": (TaskContentType.AUDIO, TaskAnswerType.RANGE_ANNOTATION),
        "annotation-video-box": (TaskContentType.VIDEO, TaskAnswerType.BOX_ANNOTATION),
        "annotation-video-range": (TaskContentType.VIDEO, TaskAnswerType.RANGE_ANNOTATION),
    }
    for name, (content_type, answer_type) in expected_media_tasks.items():
        task = active_tasks[_demo_id(f"task/{name}")]
        assert task.task_content_type == content_type
        assert task.task_answer_type == answer_type
    assert (
        active_tasks[_demo_id("task/questionnaire-photo")].data_json["questions"]
        == [
            {
                "id": "horse-count",
                "prompt": "Ile koni widzisz na zdjęciu?",
                "answer_type": "single_choice",
                "options": ["2", "3", "4"],
            }
        ]
    )
    assert active_tasks[_demo_id("task/image")].data_json["instruction"] == (
        "Opisz krótko, co przedstawia zdjęcie."
    )
    assert active_tasks[_demo_id("task/audio")].data_json["instruction"] == (
        "Opisz krótko, jakie dźwięki słychać w nagraniu."
    )
    assert active_tasks[_demo_id("task/video")].data_json["instruction"] == (
        "Opisz krótko, co dzieje się na filmie."
    )
    assert active_tasks[_demo_id("task/annotation-image-box")].data_json[
        "annotation_labels"
    ] == ["Koń"]
    assert active_tasks[_demo_id("task/annotation-audio-range")].data_json[
        "annotation_labels"
    ] == ["Mowa"]
    assert active_tasks[_demo_id("task/annotation-video-box")].data_json[
        "annotation_labels"
    ] == ["Samochód"]
    assert active_tasks[_demo_id("task/annotation-video-range")].data_json[
        "annotation_labels"
    ] == ["Samochód"]
    active_resource_files = (
        await db_session.exec(
            select(ResourceFile).where(
                col(ResourceFile.task_id).in_(
                    [
                        _demo_id(f"task/{name}")
                        for name in expected_media_tasks
                        if name != "questionnaire"
                    ]
                )
            )
        )
    ).all()
    assert len(active_resource_files) == 8
    assert next(
        resource.question_key
        for resource in active_resource_files
        if resource.task_id == _demo_id("task/questionnaire-photo")
    ) == "horse-count"
    assert all(
        resource.content_type and resource.size_bytes
        for resource in active_resource_files
    )
    assert {
        localstack.objects[resource.storage_path][0]
        for resource in active_resource_files
    } == {
        b"horses-image",
        b"audio-recording",
        b"car-video",
    }
    assignments = (await db_session.exec(select(TaskAssignment))).all()
    assert len(assignments) >= 38
    assert {assignment.status for assignment in assignments} >= {
        TaskAssignmentStatus.SUBMITTED,
        TaskAssignmentStatus.DISPUTED,
        TaskAssignmentStatus.EXPIRED,
        TaskAssignmentStatus.REJECTED_PENDING,
        TaskAssignmentStatus.REJECTED,
        TaskAssignmentStatus.RESERVED,
        TaskAssignmentStatus.ACCEPTED,
    }
    assert len((await db_session.exec(select(Dispute))).all()) == 2
    assert len((await db_session.exec(select(Notification))).all()) == 4
    assert len((await db_session.exec(select(Transaction))).all()) == 6
    assert len(localstack.objects) == 10

    ranking = await fetch_ranking(db_session)
    assert [entry["username"] for entry in ranking] == [
        "annotio_demo_rank_worker",
        "annotio_demo_rank_requester",
        "annotio_demo_rank_auditor",
    ]
    assert [entry["rejection_rate"] for entry in ranking] == [0.0, 0.1, 0.2]


@pytest.mark.asyncio
async def test_reseed_preserves_legacy_annotation_answers_and_funds_new_tasks(
    db_session, localstack, tmp_path, monkeypatch,
):
    media_dir = tmp_path / "demo_media"
    media_dir.mkdir()
    for filename in ("image.jpg", "sound.wav", "samochod.mp4"):
        (media_dir / filename).write_bytes(b"demo media")

    current_specs = demo_seed._ACTIVE_TASKS
    by_name = {spec["name"]: spec for spec in current_specs}
    old_audio = {
        **by_name["annotation-audio-range"],
        "name": "annotation-audio",
        "answer_type": TaskAnswerType.TEXT,
        "instruction": "Zapisz słowa, które słyszysz w nagraniu.",
    }
    old_audio.pop("data_json")
    legacy_specs = tuple(
        spec for spec in current_specs if not spec["name"].startswith("annotation-")
    ) + (
        {
            **by_name["annotation-image-box"],
            "name": "annotation-image",
            "answer_type": TaskAnswerType.ANNOTATION,
        },
        old_audio,
        {
            **by_name["annotation-video-box"],
            "name": "annotation-video",
            "answer_type": TaskAnswerType.ANNOTATION,
        },
    )
    with monkeypatch.context() as legacy_seed:
        legacy_seed.setattr(demo_seed, "_ACTIVE_TASKS", legacy_specs)
        await seed_demo_data(db_session, "TestDemoPassword123!", media_dir=media_dir)
        await db_session.commit()

    requester_id = _demo_id("user/annotio_demo_requester")
    wallet = await db_session.get(Wallet, requester_id)
    assert wallet is not None
    old_locked = wallet.locked_balance
    video_answer = {
        "annotation": {
            "version": 1,
            "items": [{
                "id": "range",
                "resource_id": str(_demo_id("resource/active-annotation-video")),
                "kind": "video_region",
                "label": "Samochód",
                "start_seconds": 1,
                "end_seconds": 2,
            }],
        }
    }
    audio_answer = {"answer": "Starsza transkrypcja"}
    audio_assignment = TaskAssignment(
        task_id=_demo_id("task/annotation-audio"),
        worker_id=requester_id,
        status=TaskAssignmentStatus.SUBMITTED,
        result_data_json=audio_answer,
    )
    video_assignment = TaskAssignment(
        task_id=_demo_id("task/annotation-video"),
        worker_id=requester_id,
        status=TaskAssignmentStatus.SUBMITTED,
        result_data_json=video_answer,
    )
    db_session.add_all([audio_assignment, video_assignment])
    await db_session.commit()

    await seed_demo_data(db_session, "TestDemoPassword123!", media_dir=media_dir)
    await db_session.commit()
    assert wallet.locked_balance == old_locked + Decimal("4.00")
    assert (await db_session.get(Task, _demo_id("task/annotation-audio"))).task_answer_type == TaskAnswerType.TEXT
    assert (await db_session.get(Task, _demo_id("task/annotation-video"))).task_answer_type == TaskAnswerType.ANNOTATION
    assert audio_assignment.result_data_json == audio_answer
    assert video_assignment.result_data_json == video_answer
    for name in (
        "annotation-image-box", "annotation-audio-range",
        "annotation-video-box", "annotation-video-range",
    ):
        assert await db_session.get(Task, _demo_id(f"task/{name}")) is not None

    await seed_demo_data(db_session, "TestDemoPassword123!", media_dir=media_dir)
    await db_session.commit()
    assert wallet.locked_balance == old_locked + Decimal("4.00")


@pytest.mark.asyncio
async def test_demo_seed_privacy_examples_are_processed_by_workers(
    db_session,
    fake_redis,
    localstack,
    tmp_path,
):
    await seed_demo_data(
        db_session,
        "TestDemoPassword123!",
        media_dir=tmp_path / "empty-demo-media",
    )
    await db_session.commit()

    privacy_state = await fetch_privacy_monitoring(db_session)
    assert privacy_state.pending_account_anonymizations == 1
    assert privacy_state.pending_campaign_retention == 1

    retention_resources = (await db_session.exec(select(ResourceFile))).all()
    response_files = (await db_session.exec(select(AssignmentResponseFile))).all()
    assert len(retention_resources) == 1
    assert len(response_files) == 1
    seeded_object_paths = {
        retention_resources[0].storage_path,
        response_files[0].storage_path,
    }
    assert seeded_object_paths <= localstack.objects.keys()

    now = datetime.now(timezone.utc)
    anonymized_count = await anonymize_due_accounts(db_session, fake_redis, now)
    purged_count = await purge_due_campaign_tasks(db_session, now)

    assert anonymized_count == 1
    assert purged_count == 1
    deleted_user = await db_session.get(
        User,
        _demo_id("user/annotio_demo_privacy_delete"),
    )
    assert deleted_user is not None
    assert deleted_user.is_anonymized is True
    assert deleted_user.username.startswith("deleted_")

    preserved_assignment = await db_session.get(
        TaskAssignment,
        _demo_id("assignment/retention-demo"),
    )
    assert preserved_assignment is not None
    assert preserved_assignment.status == TaskAssignmentStatus.ACCEPTED
    assert preserved_assignment.worker_id is None
    assert preserved_assignment.task_id is None
    assert preserved_assignment.worker_history_id == deleted_user.history_id
    assert preserved_assignment.task_title == "Task removed"
    assert preserved_assignment.result_data_json is None
    assert (await db_session.exec(select(ResourceFile))).all() == []
    assert (await db_session.exec(select(AssignmentResponseFile))).all() == []
    assert seeded_object_paths.isdisjoint(localstack.objects)
