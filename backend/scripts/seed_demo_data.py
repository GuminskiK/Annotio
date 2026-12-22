import argparse
import asyncio
import base64
import mimetypes
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, NotRequired, TypedDict
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_deps
from src.app.modules.audit.models.AuditEntry import AuditEntry, DecisionType
from src.app.modules.audit.models.Dispute import Dispute, DisputeStatus
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.BackupCodes import BackupCode
from src.app.modules.auth.models.Users import Role, User, validate_password_strength
from src.app.modules.auth.utils.auth_utils import get_password_hash
from src.app.modules.auth.utils.email_crypto import encrypt_email
from src.app.modules.auth.utils.users_utils import get_blind_index
from src.app.modules.campaigns.models.CampaignAuditor import CampaignAuditor
from src.app.modules.campaigns.models.Campaigns import (
    Campaign,
    CampaignStatus,
)
from src.app.modules.finance.models.Transaction import Transaction, TransactionType
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.services.transaction_service import (
    lock_funds,
    pay_the_worker,
    record_deposit,
)
from src.app.modules.notifications.models.Notifications import Notification
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType, TaskContentType

# These classes are referenced by string in model relationships and must be imported first.
_RELATIONSHIP_TARGETS = (APIKey, BackupCode, ResourceFile)


_DEMO_NAMESPACE = UUID("9e71d49f-9e90-4c65-89a8-07e88e2de88e")
_REQUESTER_USERNAME = "annotio_demo_requester"
_AUDITOR_USERNAME = "annotio_demo_auditor"
_REQUESTER_EMAIL = "annotio_demo_requester@annotio.local"
_AUDITOR_EMAIL = "annotio_demo_auditor@annotio.local"
_INITIAL_REQUESTER_BALANCE = Decimal("100.00")
_INITIAL_AUDITOR_BALANCE = Decimal("20.00")
_LEGACY_ANNOTATION_TASK_NAMES = (
    "annotation-image",
    "annotation-audio",
    "annotation-video",
)
DEMO_MEDIA_DIR = Path(__file__).resolve().parent / "demo_media"
_RETENTION_DEMO_IMAGE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


class TaskSpec(TypedDict):
    name: str
    instruction: str
    reward: Decimal
    answer_type: TaskAnswerType
    options: list[str]
    content_type: NotRequired[TaskContentType]
    data_json: NotRequired[dict[str, Any]]
    media_kind: NotRequired[str]
    media_prefix: NotRequired[str]
    media_question_key: NotRequired[str]


def _demo_id(name: str) -> UUID:
    return uuid5(_DEMO_NAMESPACE, name)


async def _ensure_user(
    session: AsyncSession,
    username: str,
    email: str,
    roles: list[Role],
    password: str,
) -> User:
    result = await session.exec(select(User).where(User.username == username))
    user = result.one_or_none()

    if user is None:
        user = await session.get(User, _demo_id(f"user/{username}"))
        if user is not None:
            if user.is_anonymized:
                return user
            raise RuntimeError(
                f"Demo user {username} already exists under a different username."
            )

        email_blind_index = get_blind_index(email)
        email_result = await session.exec(
            select(User).where(User.email_blind_index == email_blind_index)
        )
        if email_result.one_or_none() is not None:
            raise RuntimeError(f"Demo email {email} is already associated with another account.")

        user = User(
            id=_demo_id(f"user/{username}"),
            username=username,
            email=encrypt_email(email),
            email_blind_index=email_blind_index,
            hashed_password=get_password_hash(password),
            roles=roles,
            is_activated=True,
        )
        session.add(user)
        session.add(QualityMetric(user_id=user.id))
    elif user.email_blind_index != get_blind_index(email):
        raise RuntimeError(
            f"Username {username} already exists with a different email; refusing to modify it."
        )

    for role in roles:
        if role not in user.roles:
            user.roles.append(role)
    user.is_activated = True
    await session.flush()
    return user


async def _ensure_wallet(session: AsyncSession, user_id: UUID) -> Wallet:
    wallet = await session.get(Wallet, user_id)
    if wallet is None:
        wallet = Wallet(user_id=user_id)
        session.add(wallet)
        await session.flush()
    return wallet


async def _ensure_campaign(
    session: AsyncSession,
    *,
    name: str,
    title: str,
    description: str,
    requester_id: UUID,
    status: CampaignStatus,
    locked_budget: Decimal = Decimal(0),
    completed_at: datetime | None = None,
) -> Campaign:
    campaign_id = _demo_id(f"campaign/{name}")
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        campaign = Campaign(
            id=campaign_id,
            title=title,
            description=description,
            requester_id=requester_id,
            auto_accept_delay_hours=settings.AUTO_ACCEPT_DELAY_HOURS,
            status=status,
            locked_budget=locked_budget,
            completed_at=completed_at,
        )
        session.add(campaign)
    elif campaign.requester_id != requester_id:
        raise RuntimeError(f"Demo campaign {name} is owned by a different account.")
    elif completed_at is not None and campaign.completed_at is None:
        campaign.completed_at = completed_at
        campaign.status = status
        session.add(campaign)
    return campaign


_ACTIVE_TASKS: tuple[TaskSpec, ...] = (
    {
        "name": "text-review",
        "instruction": "Przeczytaj opis produktu i napisz jednozdaniowe podsumowanie.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.TEXT,
        "options": [],
    },
    {
        "name": "single-choice",
        "instruction": "Wybierz kategorię najlepiej pasującą do przykładowego produktu.",
        "reward": Decimal("1.50"),
        "answer_type": TaskAnswerType.SINGLE_CHOICE,
        "options": ["Elektronika", "Dom i ogród", "Sport"],
    },
    {
        "name": "multiple-choice",
        "instruction": "Zaznacz wszystkie cechy pasujące do opisu.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.MULTIPLE_CHOICE,
        "options": ["Trwały", "Lekki", "Wodoodporny"],
    },
    {
        "name": "expired",
        "instruction": "Sprawdź, czy podany tekst zawiera nazwę miasta.",
        "reward": Decimal("0.75"),
        "answer_type": TaskAnswerType.TEXT,
        "options": [],
    },
    {
        "name": "appeal",
        "instruction": "Oceń, czy krótki komentarz jest zgodny z podanym tematem.",
        "reward": Decimal("0.75"),
        "answer_type": TaskAnswerType.SINGLE_CHOICE,
        "options": ["Zgodny", "Niezgodny"],
    },
    {
        "name": "rejected",
        "instruction": "Wpisz główny temat krótkiej opinii.",
        "reward": Decimal("0.75"),
        "answer_type": TaskAnswerType.TEXT,
        "options": [],
    },
    {
        "name": "reserved",
        "instruction": "Wybierz ton wypowiedzi.",
        "reward": Decimal("0.75"),
        "answer_type": TaskAnswerType.SINGLE_CHOICE,
        "options": ["Pozytywny", "Neutralny", "Negatywny"],
    },
    {
        "name": "open",
        "instruction": "Wybierz wszystkie słowa opisujące podany produkt.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.MULTIPLE_CHOICE,
        "options": ["Praktyczny", "Nowoczesny", "Ekologiczny"],
    },
    {
        "name": "questionnaire",
        "instruction": "",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.QUESTIONNAIRE,
        "content_type": TaskContentType.QUESTIONNAIRE,
        "options": [],
        "data_json": {
            "questions": [
                {
                    "id": "description",
                    "prompt": "Opisz krótko, co przedstawia materiał.",
                    "answer_type": "text",
                },
                {
                    "id": "mood",
                    "prompt": "Jaki nastrój najlepiej pasuje do materiału?",
                    "answer_type": "single_choice",
                    "options": ["Spokojny", "Energetyczny", "Neutralny"],
                },
            ],
        },
    },
    {
        "name": "questionnaire-photo",
        "instruction": "",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.QUESTIONNAIRE,
        "content_type": TaskContentType.QUESTIONNAIRE,
        "options": [],
        "media_kind": "image",
        "media_prefix": "image",
        "media_question_key": "horse-count",
        "data_json": {
            "questions": [
                {
                    "id": "horse-count",
                    "prompt": "Ile koni widzisz na zdjęciu?",
                    "answer_type": "single_choice",
                    "options": ["2", "3", "4"],
                },
            ],
        },
    },
    {
        "name": "image",
        "instruction": "Opisz krótko, co przedstawia zdjęcie.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.TEXT,
        "options": [],
        "content_type": TaskContentType.IMAGE,
        "media_kind": "image",
        "media_prefix": "image",
    },
    {
        "name": "audio",
        "instruction": "Opisz krótko, jakie dźwięki słychać w nagraniu.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.TEXT,
        "options": [],
        "content_type": TaskContentType.AUDIO,
        "media_kind": "audio",
        "media_prefix": "sound",
    },
    {
        "name": "video",
        "instruction": "Opisz krótko, co dzieje się na filmie.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.TEXT,
        "options": [],
        "content_type": TaskContentType.VIDEO,
        "media_kind": "video",
        "media_prefix": "samochod",
    },
    {
        "name": "annotation-image-box",
        "instruction": "Zaznacz wszystkie konie widoczne na zdjęciu.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.BOX_ANNOTATION,
        "options": [],
        "content_type": TaskContentType.IMAGE,
        "media_kind": "image",
        "media_prefix": "image",
        "data_json": {
            "instruction": "Zaznacz wszystkie konie widoczne na zdjęciu.",
            "annotation_labels": ["Koń"],
        },
    },
    {
        "name": "annotation-audio-range",
        "instruction": "Zaznacz przedziały z mową i zapisz usłyszane słowa.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.RANGE_ANNOTATION,
        "options": [],
        "content_type": TaskContentType.AUDIO,
        "media_kind": "audio",
        "media_prefix": "sound",
        "data_json": {
            "instruction": "Zaznacz przedziały z mową i zapisz usłyszane słowa.",
            "annotation_labels": ["Mowa"],
        },
    },
    {
        "name": "annotation-video-box",
        "instruction": "Zaznacz samochód widoczny na filmie.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.BOX_ANNOTATION,
        "options": [],
        "content_type": TaskContentType.VIDEO,
        "media_kind": "video",
        "media_prefix": "samochod",
        "data_json": {
            "instruction": "Zaznacz samochód widoczny na filmie.",
            "annotation_labels": ["Samochód"],
        },
    },
    {
        "name": "annotation-video-range",
        "instruction": "Zaznacz przedziały z widocznym samochodem i opisz je.",
        "reward": Decimal("1.00"),
        "answer_type": TaskAnswerType.RANGE_ANNOTATION,
        "options": [],
        "content_type": TaskContentType.VIDEO,
        "media_kind": "video",
        "media_prefix": "samochod",
        "data_json": {
            "instruction": "Zaznacz przedziały z widocznym samochodem i opisz je.",
            "annotation_labels": ["Samochód"],
        },
    },
)


async def _ensure_task(
    session: AsyncSession,
    campaign: Campaign,
    requester_id: UUID,
    task_spec: TaskSpec,
    *,
    required_assignments: int = 1,
    content_type: TaskContentType = TaskContentType.TEXT,
) -> Task:
    name = task_spec["name"]
    task_id = _demo_id(f"task/{name}")
    task = await session.get(Task, task_id)
    desired_content_type = task_spec.get("content_type", content_type)
    data_json = task_spec.get(
        "data_json",
        {
            "instruction": task_spec["instruction"],
            "options": task_spec["options"],
        },
    )
    if task is None:
        task = Task(
            id=task_id,
            campaign_id=campaign.id,
            owner_id=requester_id,
            reward=task_spec["reward"],
            required_assignments=required_assignments,
            time_limit_minutes=30,
            task_content_type=desired_content_type,
            task_answer_type=task_spec["answer_type"],
            data_json=data_json,
        )
        session.add(task)
    elif task.campaign_id != campaign.id:
        raise RuntimeError(f"Demo task {name} belongs to a different campaign.")
    else:
        task.required_assignments = required_assignments
        task.task_content_type = desired_content_type
        task.task_answer_type = task_spec["answer_type"]
        task.data_json = data_json
        session.add(task)
    return task


def _find_demo_media(media_dir: Path) -> dict[str, list[tuple[Path, str]]]:
    media_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, list[tuple[Path, str]]] = {
        "image": [],
        "audio": [],
        "video": [],
    }
    for path in sorted(media_dir.iterdir(), key=lambda item: item.name.casefold()):
        if (
            not path.is_file()
            or path.name.startswith(".")
            or path.stat().st_size == 0
        ):
            continue
        content_type, _ = mimetypes.guess_type(path.name)
        if not content_type:
            continue
        media_kind = content_type.partition("/")[0].lower()
        if media_kind in files and not (
            media_kind == "image" and content_type == "image/svg+xml"
        ):
            files[media_kind].append((path, content_type))
    return files


def _select_demo_media(
    media_files: dict[str, list[tuple[Path, str]]],
    media_kind: str,
    preferred_prefix: str,
) -> tuple[Path, str] | None:
    candidates = media_files[media_kind]
    return next(
        (
            item
            for item in candidates
            if item[0].stem.casefold().startswith(preferred_prefix.casefold())
        ),
        candidates[0] if candidates else None,
    )


async def _ensure_resource_file(
    session: AsyncSession,
    *,
    task_id: UUID,
    name: str,
    filename: str,
    retention_period: datetime | None = None,
    source_path: Path | None = None,
    content_type: str = "image/png",
    question_key: str | None = None,
) -> ResourceFile:
    file_id = _demo_id(f"resource/{name}")
    file = await session.get(ResourceFile, file_id)
    if file is not None:
        if file.question_key != question_key:
            file.question_key = question_key
            session.add(file)
        return file

    if source_path is None:
        data = _RETENTION_DEMO_IMAGE
        storage_path = await object_storage.upload(
            data,
            filename,
            content_type,
            prefix="tasks",
        )
        size_bytes = len(data)
    else:
        storage_path = await object_storage.upload_file(
            source_path,
            filename,
            content_type,
            prefix="tasks",
        )
        size_bytes = source_path.stat().st_size
    file = ResourceFile(
        id=file_id,
        task_id=task_id,
        question_key=question_key,
        storage_path=storage_path,
        original_name=filename,
        content_type=content_type,
        size_bytes=size_bytes,
        retention_period=retention_period,
    )
    session.add(file)
    return file


async def _ensure_response_file(
    session: AsyncSession,
    *,
    assignment_id: UUID,
    name: str,
    filename: str,
) -> AssignmentResponseFile:
    file_id = _demo_id(f"response-file/{name}")
    file = await session.get(AssignmentResponseFile, file_id)
    if file is not None:
        return file

    content_type = "image/png"
    storage_path = await object_storage.upload(
        _RETENTION_DEMO_IMAGE,
        filename,
        content_type,
        prefix="assignment-responses",
    )
    file = AssignmentResponseFile(
        id=file_id,
        assignment_id=assignment_id,
        question_key="photo",
        storage_path=storage_path,
        original_name=filename,
        content_type=content_type,
        size_bytes=len(_RETENTION_DEMO_IMAGE),
    )
    session.add(file)
    return file


async def _ensure_assignment(
    session: AsyncSession,
    *,
    name: str,
    task: Task,
    worker_id: UUID,
    status: TaskAssignmentStatus,
    answer: str | list[str] | None = None,
) -> TaskAssignment:
    assignment_id = _demo_id(f"assignment/{name}")
    assignment = await session.get(TaskAssignment, assignment_id)
    if assignment is not None:
        return assignment

    now = datetime.now(timezone.utc)
    is_submitted = status not in {
        TaskAssignmentStatus.RESERVED,
        TaskAssignmentStatus.EXPIRED,
    }
    is_rejected = status in {
        TaskAssignmentStatus.REJECTED_PENDING,
        TaskAssignmentStatus.REJECTED,
        TaskAssignmentStatus.DISPUTED,
    }
    assignment = TaskAssignment(
        id=assignment_id,
        task_id=task.id,
        worker_id=worker_id,
        status=status,
        token=f"demo-{assignment_id.hex}",
        reserved_at=now - timedelta(days=2),
        expires_at=(
            now - timedelta(days=1)
            if status == TaskAssignmentStatus.EXPIRED
            else now + timedelta(minutes=30)
        ),
        submitted_at=now - timedelta(days=1) if is_submitted else None,
        rejected_at=now - timedelta(hours=12) if is_rejected else None,
        quality_processed_at=(
            now - timedelta(hours=11)
            if status in {TaskAssignmentStatus.ACCEPTED, TaskAssignmentStatus.REJECTED}
            else None
        ),
        result_data_json={"answer": answer} if answer is not None else None,
    )
    session.add(assignment)
    return assignment


async def _ensure_ranking_history(
    session: AsyncSession,
    *,
    campaign: Campaign,
    requester_id: UUID,
    workers: list[User],
) -> None:
    task_count = max(10, settings.MIN_RANKING_TASK_NUMBER)
    rejected_counts = (0, max(1, task_count // 10), max(2, task_count // 5))

    for task_index in range(task_count):
        task = await _ensure_task(
            session,
            campaign,
            requester_id,
            {
                "name": f"ranking-{task_index + 1:02}",
                "instruction": "Oceń krótką, przykładową opinię produktu.",
                "reward": Decimal("0.00"),
                "answer_type": TaskAnswerType.TEXT,
                "options": [],
            },
            required_assignments=len(workers),
        )
        for worker_index, worker in enumerate(workers):
            rejected = task_index < rejected_counts[worker_index]
            await _ensure_assignment(
                session,
                name=f"ranking/{worker.username}/{task_index + 1:02}",
                task=task,
                worker_id=worker.id,
                status=(
                    TaskAssignmentStatus.REJECTED
                    if rejected
                    else TaskAssignmentStatus.ACCEPTED
                ),
                answer=(
                    "Przykładowa odpowiedź wymagająca poprawy."
                    if rejected
                    else "Przykładowa odpowiedź zgodna z instrukcją."
                ),
            )

    for worker, rejected_count in zip(workers, rejected_counts):
        metric = await session.get(QualityMetric, worker.id)
        if metric is not None and metric.total_tasks == 0:
            metric.total_tasks = task_count
            metric.rejected_tasks = rejected_count
            metric.rejection_rate = rejected_count / task_count
            metric.blocked = (
                metric.total_tasks >= settings.MIN_RANKING_TASK_NUMBER
                and metric.rejection_rate >= settings.MAX_REJECTION_RATE
            )
            session.add(metric)


async def _ensure_retention_examples(
    session: AsyncSession,
    *,
    requester: User,
    deletion_demo_user: User,
) -> None:
    now = datetime.now(timezone.utc)
    completed_at = now - timedelta(days=settings.TASK_RETENTION_DAYS + 1)
    campaign = await _ensure_campaign(
        session,
        name="retention-demo",
        title="Przykład retencji danych",
        description="Zakończona kampania z plikami przeznaczonymi do usunięcia przez retencję.",
        requester_id=requester.id,
        status=CampaignStatus.FINISHED,
        completed_at=completed_at,
    )
    task = await _ensure_task(
        session,
        campaign,
        requester.id,
        {
            "name": "retention-demo",
            "instruction": "Przykładowe zadanie z plikiem obrazu.",
            "reward": Decimal("0.00"),
            "answer_type": TaskAnswerType.FILE,
            "options": [],
        },
        content_type=TaskContentType.IMAGE,
    )
    retention_period = (campaign.completed_at or completed_at) + timedelta(
        days=settings.TASK_RETENTION_DAYS
    )
    await _ensure_resource_file(
        session,
        task_id=task.id,
        name="retention-demo",
        filename="retention-source.png",
        retention_period=retention_period,
    )

    if deletion_demo_user.is_anonymized:
        return

    assignment = await _ensure_assignment(
        session,
        name="retention-demo",
        task=task,
        worker_id=deletion_demo_user.id,
        status=TaskAssignmentStatus.ACCEPTED,
        answer="Odpowiedź demonstracyjna do anonimizacji.",
    )
    await _ensure_response_file(
        session,
        assignment_id=assignment.id,
        name="retention-demo",
        filename="retention-response.png",
    )


async def _ensure_audit_entry(
    session: AsyncSession,
    *,
    name: str,
    assignment_id: UUID,
    auditor_id: UUID,
    decision: DecisionType,
    reason: str,
) -> None:
    entry_id = _demo_id(f"audit/{name}")
    if await session.get(AuditEntry, entry_id) is None:
        session.add(
            AuditEntry(
                id=entry_id,
                assignment_id=assignment_id,
                auditor_id=auditor_id,
                decision=decision,
                reason=reason,
            )
        )


async def seed_demo_data(
    session: AsyncSession,
    password: str,
    *,
    media_dir: Path | None = None,
) -> None:
    demo_media = _find_demo_media(media_dir or DEMO_MEDIA_DIR)
    active_task_specs: list[TaskSpec] = []
    task_media: dict[str, tuple[Path, str]] = {}
    missing_media_kinds: set[str] = set()
    for spec in _ACTIVE_TASKS:
        media_kind = spec.get("media_kind")
        if media_kind is None:
            active_task_specs.append(spec)
            continue
        media_prefix = spec.get("media_prefix")
        if media_prefix is None:
            raise RuntimeError(f"Media task {spec['name']} has no filename prefix.")
        selected_media = _select_demo_media(
            demo_media,
            media_kind,
            media_prefix,
        )
        if selected_media is None:
            missing_media_kinds.add(media_kind)
            continue
        active_task_specs.append(spec)
        task_media[spec["name"]] = selected_media

    if missing_media_kinds:
        print(
            "Some demo media tasks were skipped because no "
            f"{', '.join(sorted(missing_media_kinds))} files were found in "
            f"{media_dir or DEMO_MEDIA_DIR}."
        )

    requester = await _ensure_user(
        session,
        _REQUESTER_USERNAME,
        _REQUESTER_EMAIL,
        [Role.REQUESTER, Role.WORKER],
        password,
    )
    auditor = await _ensure_user(
        session,
        _AUDITOR_USERNAME,
        _AUDITOR_EMAIL,
        [Role.AUDITOR, Role.WORKER],
        password,
    )
    ranking_workers = [
        await _ensure_user(
            session,
            username,
            f"{username}@example.com",
            roles,
            password,
        )
        for username, roles in (
            ("annotio_demo_rank_worker", [Role.WORKER]),
            ("annotio_demo_rank_requester", [Role.REQUESTER, Role.WORKER]),
            ("annotio_demo_rank_auditor", [Role.AUDITOR, Role.WORKER]),
        )
    ]
    deletion_demo_user = await _ensure_user(
        session,
        "annotio_demo_privacy_delete",
        "annotio_demo_privacy_delete@example.com",
        [Role.WORKER],
        password,
    )
    if (
        not deletion_demo_user.is_anonymized
        and deletion_demo_user.deletion_requested_at is None
    ):
        deletion_demo_user.deletion_requested_at = datetime.now(timezone.utc) - timedelta(
            days=settings.ACCOUNT_ANONYMIZATION_DELAY_DAYS + 1
        )
        session.add(deletion_demo_user)

    requester_wallet = await _ensure_wallet(session, requester.id)
    await _ensure_wallet(session, auditor.id)
    for worker in ranking_workers:
        await _ensure_wallet(session, worker.id)
    await _ensure_wallet(session, deletion_demo_user.id)
    for user in (requester, auditor):
        if await session.get(QualityMetric, user.id) is None:
            session.add(QualityMetric(user_id=user.id))

    total_budget = sum(
        (spec["reward"] for spec in active_task_specs),
        start=Decimal(0),
    )
    for name in _LEGACY_ANNOTATION_TASK_NAMES:
        legacy_task = await session.get(Task, _demo_id(f"task/{name}"))
        if legacy_task is not None:
            if legacy_task.campaign_id != _demo_id("campaign/active"):
                raise RuntimeError(f"Demo task {name} belongs to a different campaign.")
            total_budget += legacy_task.reward * legacy_task.required_assignments
    active_campaign = await _ensure_campaign(
        session,
        name="active",
        title="Annotio — kampania demonstracyjna",
        description="Przykładowe taski, historia wykonań, spór i kolejka audytora.",
        requester_id=requester.id,
        status=CampaignStatus.ACTIVE,
        locked_budget=total_budget,
    )
    draft_campaign = await _ensure_campaign(
        session,
        name="draft",
        title="Szkic do publikacji",
        description="Szkic z gotowym taskiem do przetestowania publikacji.",
        requester_id=requester.id,
        status=CampaignStatus.DRAFT,
    )
    ranking_campaign = await _ensure_campaign(
        session,
        name="ranking",
        title="Przykładowa historia rankingu",
        description="Zakończone przykładowe zadania dla trzech profili z różnymi wynikami.",
        requester_id=requester.id,
        status=CampaignStatus.ACTIVE,
    )
    await _ensure_ranking_history(
        session,
        campaign=ranking_campaign,
        requester_id=requester.id,
        workers=ranking_workers,
    )
    await _ensure_retention_examples(
        session,
        requester=requester,
        deletion_demo_user=deletion_demo_user,
    )

    tasks: dict[str, Task] = {}
    for spec in active_task_specs:
        task = await _ensure_task(session, active_campaign, requester.id, spec)
        tasks[spec["name"]] = task
        media = task_media.get(spec["name"])
        if media is not None:
            source_path, content_type = media
            await _ensure_resource_file(
                session,
                task_id=task.id,
                name=f"active-{spec['name']}",
                filename=source_path.name,
                source_path=source_path,
                content_type=content_type,
                question_key=spec.get("media_question_key"),
            )
    await _ensure_task(
        session,
        draft_campaign,
        requester.id,
        {
            "name": "draft-task",
            "instruction": "Napisz krótkie podsumowanie przykładowego zdania.",
            "reward": Decimal("1.00"),
            "answer_type": TaskAnswerType.TEXT,
            "options": [],
        },
    )

    result_assignments = {
        "accepted": await _ensure_assignment(
            session,
            name="accepted",
            task=tasks["text-review"],
            worker_id=auditor.id,
            status=TaskAssignmentStatus.ACCEPTED,
            answer="Produkt do codziennego użytku.",
        ),
        "submitted": await _ensure_assignment(
            session,
            name="submitted",
            task=tasks["single-choice"],
            worker_id=requester.id,
            status=TaskAssignmentStatus.SUBMITTED,
            answer="Elektronika",
        ),
        "disputed": await _ensure_assignment(
            session,
            name="disputed",
            task=tasks["multiple-choice"],
            worker_id=requester.id,
            status=TaskAssignmentStatus.DISPUTED,
            answer=["Lekki", "Trwały"],
        ),
        "expired": await _ensure_assignment(
            session,
            name="expired",
            task=tasks["expired"],
            worker_id=requester.id,
            status=TaskAssignmentStatus.EXPIRED,
        ),
        "appeal": await _ensure_assignment(
            session,
            name="appeal",
            task=tasks["appeal"],
            worker_id=requester.id,
            status=TaskAssignmentStatus.REJECTED_PENDING,
            answer="Zgodny",
        ),
        "rejected": await _ensure_assignment(
            session,
            name="rejected",
            task=tasks["rejected"],
            worker_id=requester.id,
            status=TaskAssignmentStatus.REJECTED,
            answer="Jakość produktu",
        ),
        "reserved": await _ensure_assignment(
            session,
            name="reserved",
            task=tasks["reserved"],
            worker_id=auditor.id,
            status=TaskAssignmentStatus.RESERVED,
        ),
    }

    campaign_auditor_id = _demo_id("campaign-auditor/active")
    if await session.get(CampaignAuditor, campaign_auditor_id) is None:
        session.add(
            CampaignAuditor(
                id=campaign_auditor_id,
                campaign_id=active_campaign.id,
                auditor_id=auditor.id,
            )
        )

    dispute_specs = (
        ("open", "Nie zgadzam się z oceną; odpowiedź spełnia instrukcję.", "disputed", DisputeStatus.OPEN),
        (
            "resolved",
            "Proszę o ponowne sprawdzenie odpowiedzi.",
            "rejected",
            DisputeStatus.RESOLVED_REJECTED,
        ),
    )
    for name, reason, assignment_name, status in dispute_specs:
        dispute_id = _demo_id(f"dispute/{name}")
        if await session.get(Dispute, dispute_id) is None:
            session.add(
                Dispute(
                    id=dispute_id,
                    assignment_id=result_assignments[assignment_name].id,
                    worker_reason=reason,
                    status=status,
                )
            )

    await _ensure_audit_entry(
        session,
        name="accepted",
        assignment_id=result_assignments["accepted"].id,
        auditor_id=auditor.id,
        decision=DecisionType.ACCEPT,
        reason="Odpowiedź jest kompletna i zgodna z instrukcją.",
    )
    for assignment_name in ("appeal", "rejected"):
        await _ensure_audit_entry(
            session,
            name=assignment_name,
            assignment_id=result_assignments[assignment_name].id,
            auditor_id=auditor.id,
            decision=DecisionType.REJECT,
            reason="Odpowiedź nie spełnia kryteriów przykładowego taska.",
        )

    now = datetime.now(timezone.utc)
    for name, recipient_id, message, read in (
        (
            "requester-unread",
            requester.id,
            "Witamy! To przykładowe powiadomienie dla zleceniodawcy.",
            False,
        ),
        (
            "requester-read",
            requester.id,
            "Szkic kampanii jest gotowy do publikacji po dodaniu taska.",
            True,
        ),
        (
            "auditor-unread",
            auditor.id,
            "Masz przykładowy wynik do oceny w kolejce audytora.",
            False,
        ),
        (
            "auditor-read",
            auditor.id,
            "Przypisano Cię do kampanii demonstracyjnej.",
            True,
        ),
    ):
        notification_id = _demo_id(f"notification/{name}")
        if await session.get(Notification, notification_id) is None:
            session.add(
                Notification(
                    id=notification_id,
                    recipient_user_id=recipient_id,
                    sender_user_id=requester.id,
                    message=message,
                    created_at=now - timedelta(days=1),
                    read_at=now - timedelta(hours=12) if read else None,
                )
            )

    await session.flush()
    await _ensure_financial_history(
        session,
        requester_id=requester.id,
        auditor_id=auditor.id,
        requester_wallet=requester_wallet,
        campaign=active_campaign,
        accepted_assignment=result_assignments["accepted"],
        total_budget=total_budget,
    )


async def _ensure_financial_history(
    session: AsyncSession,
    *,
    requester_id: UUID,
    auditor_id: UUID,
    requester_wallet: Wallet,
    campaign: Campaign,
    accepted_assignment: TaskAssignment,
    total_budget: Decimal,
) -> None:
    release_reference = uuid5(
        NAMESPACE_URL,
        f"requester-release:{accepted_assignment.id}",
    )
    expected_references = {
        _demo_id("transaction/requester-deposit"),
        campaign.id,
        _demo_id("transaction/auditor-deposit"),
        accepted_assignment.id,
        release_reference,
    }
    result = await session.exec(
        select(Transaction).where(col(Transaction.reference_id).in_(expected_references))
    )
    existing_references = {transaction.reference_id for transaction in result.all()}
    if existing_references == expected_references:
        initial_lock_result = await session.exec(
            select(Transaction).where(
                Transaction.reference_id == campaign.id,
                Transaction.wallet_id == requester_id,
                Transaction.type == TransactionType.LOCK_FUNDS,
            )
        )
        initial_lock = initial_lock_result.one_or_none()
        if initial_lock is None:
            raise RuntimeError(
                "The demo campaign budget transaction is missing or has an invalid type."
            )

        adjustment_description = f"Demo budget adjustment for campaign {campaign.id}"
        adjustments_result = await session.exec(
            select(Transaction).where(
                Transaction.wallet_id == requester_id,
                Transaction.type == TransactionType.LOCK_FUNDS,
                Transaction.description == adjustment_description,
            )
        )
        adjusted_budget = sum(
            (transaction.amount for transaction in adjustments_result.all()),
            start=Decimal(0),
        )
        required_adjustment = max(
            Decimal(0),
            total_budget - initial_lock.amount,
        )
        adjustment_amount = required_adjustment - adjusted_budget
        if adjustment_amount > 0:
            adjustment_reference = _demo_id(
                f"transaction/active-budget-adjustment/{total_budget}"
            )
            previous_adjustment = await session.exec(
                select(Transaction).where(
                    Transaction.reference_id == adjustment_reference
                )
            )
            if previous_adjustment.one_or_none() is not None:
                raise RuntimeError(
                    "The demo campaign budget adjustment ledger is inconsistent."
                )
            await lock_funds(
                session,
                requester_id,
                adjustment_amount,
                reference_id=adjustment_reference,
                description=adjustment_description,
                commit=False,
            )
            campaign.locked_budget += adjustment_amount
            session.add(campaign)
        return
    if existing_references:
        raise RuntimeError(
            "Demo financial history is incomplete; refusing to apply partial wallet changes."
        )

    auditor_wallet = await session.get(Wallet, auditor_id)
    if (
        requester_wallet.available_balance != 0
        or requester_wallet.locked_balance != 0
        or auditor_wallet is None
        or auditor_wallet.available_balance != 0
        or auditor_wallet.locked_balance != 0
    ):
        raise RuntimeError(
            "Demo wallets already contain funds but have no matching demo ledger; "
            "refusing to alter existing balances."
        )

    existing_transactions = await session.exec(
        select(Transaction).where(col(Transaction.wallet_id).in_([requester_id, auditor_id]))
    )
    if existing_transactions.first() is not None:
        raise RuntimeError(
            "Demo wallets have existing transactions without the demo ledger; "
            "refusing to add seed transactions."
        )

    await record_deposit(
        session,
        requester_id,
        _INITIAL_REQUESTER_BALANCE + total_budget,
        reference_id=_demo_id("transaction/requester-deposit"),
        description="Demo opening balance",
        commit=False,
    )
    await lock_funds(
        session,
        requester_id,
        total_budget,
        reference_id=campaign.id,
        description="Demo campaign budget",
        commit=False,
    )
    await record_deposit(
        session,
        auditor_id,
        _INITIAL_AUDITOR_BALANCE,
        reference_id=_demo_id("transaction/auditor-deposit"),
        description="Demo opening balance",
        commit=False,
    )
    await pay_the_worker(
        session,
        worker_id=auditor_id,
        campaign_id=campaign.id,
        amount=accepted_assignment.task.reward,
        reference_id=accepted_assignment.id,
        commit=False,
    )


async def _run(password: str) -> None:
    async with db_deps.AsyncSessionLocal() as session:
        try:
            await seed_demo_data(session, password)
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create reusable Annotio demo users, campaigns, tasks, and history."
    )
    parser.add_argument(
        "--confirm-development",
        action="store_true",
        help="Required explicit confirmation; never run this against production.",
    )
    args = parser.parse_args()
    if not args.confirm_development:
        parser.error("Pass --confirm-development only when targeting a development database.")

    password = os.environ.get("ANNOTIO_DEMO_PASSWORD")
    if not password:
        parser.error("Set ANNOTIO_DEMO_PASSWORD to a password for the demo accounts.")
    try:
        validate_password_strength(password)
    except ValueError as error:
        parser.error(f"ANNOTIO_DEMO_PASSWORD does not meet the account password rules: {error}")

    asyncio.run(_run(password))
    print(
        "Demo data is ready: annotio_demo_requester, annotio_demo_auditor."
    )


if __name__ == "__main__":
    main()
