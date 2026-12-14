import re
from typing import Any, cast
from uuid import UUID

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    CampaignNotFoundException,
    ConflictException,
    TaskNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType

logger = get_logger(__name__)


def _instruction_for_task(task: Task) -> str | list[dict[str, str]]:
    if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
        return [
            {"question_id": question["id"], "text": question["prompt"]}
            for question in task.data_json.get("questions", [])
        ]
    return str(task.data_json.get("instruction") or "")


def _serialize_result(task: Task, assignment: TaskAssignment) -> dict[str, Any]:
    result = assignment.result_data_json or {}
    if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
        answers = result.get("answers", {})
        questions = task.data_json.get("questions", [])
        return {
            "assignment_id": str(assignment.id),
            "answers": [
                {
                    "question_id": question["id"],
                    "question": question["prompt"],
                    "answer": answers.get(question["id"]),
                }
                for question in questions
            ],
        }
    return {"assignment_id": str(assignment.id), **result}


def _safe_archive_filename(filename: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", basename).strip("._")
    return cleaned[:180] or "response-file"


def _result_file_data(
    file: AssignmentResponseFile,
    archive_paths: dict[UUID, str] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": str(file.id),
        "assignment_id": str(file.assignment_id),
        "question_key": file.question_key,
        "original_name": file.original_name,
        "content_type": file.content_type,
        "size_bytes": file.size_bytes,
    }
    if archive_paths is None:
        result["url"] = (
            f"/api/task_assignments/{file.assignment_id}/response-files/{file.id}"
        )
    else:
        result["archive_path"] = archive_paths[file.id]
    return result


def _task_export_data(
    task: Task,
    assignments: list[TaskAssignment],
    files: list[AssignmentResponseFile],
    archive_paths: dict[UUID, str] | None = None,
) -> dict[str, Any]:
    return {
        "task_id": str(task.id),
        "instruction": _instruction_for_task(task),
        "results": [_serialize_result(task, assignment) for assignment in assignments],
        "files": [_result_file_data(file, archive_paths) for file in files],
    }


async def _accepted_count(session: AsyncSession, task_id: UUID) -> int:
    result = await session.exec(
        select(func.count(col(TaskAssignment.id))).where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
        )
    )
    return int(result.one())


async def _files_for_assignments(
    session: AsyncSession,
    assignment_ids: list[UUID],
) -> list[AssignmentResponseFile]:
    if not assignment_ids:
        return []
    result = await session.exec(
        select(AssignmentResponseFile)
        .where(col(AssignmentResponseFile.assignment_id).in_(assignment_ids))
        .order_by(
            col(AssignmentResponseFile.assignment_id),
            col(AssignmentResponseFile.id),
        )
    )
    return list(result.all())


async def fetch_task_export_bundle(
    session: AsyncSession,
    task_id: UUID,
    user_id: UUID,
    new_only: bool = False,
) -> tuple[dict[str, Any], list[UUID], list[AssignmentResponseFile]]:
    task_result = await session.exec(
        select(Task).where(Task.id == task_id, Task.owner_id == user_id)
    )
    task = task_result.one_or_none()
    if task is None:
        logger.warning(
            "task_result_export_failed_not_found",
            task_id=str(task_id),
            user_id=str(user_id),
        )
        raise TaskNotFoundException()

    if await _accepted_count(session, task_id) < task.required_assignments:
        raise ConflictException(
            "Task results are available only after all required assignments are accepted"
        )

    query = select(TaskAssignment).where(
        TaskAssignment.task_id == task_id,
        TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
        cast(Any, TaskAssignment.result_data_json).is_not(None),
    )
    if new_only:
        query = query.where(cast(Any, TaskAssignment.downloaded).is_(False))
    assignment_result = await session.exec(
        query.order_by(col(TaskAssignment.reserved_at))
    )
    assignments = list(assignment_result.all())
    assignment_ids = [assignment.id for assignment in assignments]
    files = await _files_for_assignments(session, assignment_ids)
    payload = {
        "task_id": str(task.id),
        "instruction": _instruction_for_task(task),
        "results": [_serialize_result(task, assignment) for assignment in assignments],
        "files": [_result_file_data(file) for file in files],
    }
    return payload, assignment_ids, files


async def fetch_campaign_export_bundle(
    session: AsyncSession,
    campaign_id: UUID,
    user_id: UUID,
    new_only: bool = False,
) -> tuple[dict[str, Any], list[UUID], list[AssignmentResponseFile]]:
    campaign_result = await session.exec(
        select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.requester_id == user_id,
        )
    )
    if campaign_result.one_or_none() is None:
        logger.warning(
            "campaign_result_export_failed_not_found",
            campaign_id=str(campaign_id),
            user_id=str(user_id),
        )
        raise CampaignNotFoundException()

    accepted_result = await session.exec(
        select(TaskAssignment, Task)
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            Task.campaign_id == campaign_id,
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
            cast(Any, TaskAssignment.result_data_json).is_not(None),
        )
        .order_by(col(Task.id), col(TaskAssignment.reserved_at))
    )
    accepted_by_task: dict[UUID, tuple[Task, list[TaskAssignment]]] = {}
    for assignment, task in accepted_result.all():
        if task.id not in accepted_by_task:
            accepted_by_task[task.id] = (task, [])
        accepted_by_task[task.id][1].append(assignment)

    completed: dict[UUID, tuple[Task, list[TaskAssignment]]] = {}
    for task_id, (task, assignments) in accepted_by_task.items():
        if len(assignments) >= task.required_assignments:
            selected = (
                [assignment for assignment in assignments if not assignment.downloaded]
                if new_only
                else assignments
            )
            if selected:
                completed[task_id] = (task, selected)

    selected_ids = [
        assignment.id
        for _, assignments in completed.values()
        for assignment in assignments
    ]
    files = await _files_for_assignments(session, selected_ids)
    files_by_assignment: dict[UUID, list[AssignmentResponseFile]] = {}
    for file in files:
        files_by_assignment.setdefault(file.assignment_id, []).append(file)

    payload = {
        "campaign_id": str(campaign_id),
        "results": [
            _task_export_data(
                task,
                assignments,
                [
                    file
                    for assignment in assignments
                    for file in files_by_assignment.get(assignment.id, [])
                ],
            )
            for task, assignments in completed.values()
        ],
    }
    return payload, selected_ids, files


async def build_export_manifest(
    session: AsyncSession,
    task_id: UUID | None,
    campaign_id: UUID | None,
    assignment_ids: list[UUID],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not assignment_ids:
        raise ConflictException("No accepted responses are available for this export")

    assignments_result = await session.exec(
        select(TaskAssignment, Task)
        .join(Task, col(Task.id) == col(TaskAssignment.task_id))
        .where(
            col(TaskAssignment.id).in_(assignment_ids),
            TaskAssignment.status == TaskAssignmentStatus.ACCEPTED,
            cast(Any, TaskAssignment.result_data_json).is_not(None),
        )
        .order_by(col(Task.id), col(TaskAssignment.reserved_at))
    )
    assignments_by_task: dict[UUID, tuple[Task, list[TaskAssignment]]] = {}
    for assignment, task in assignments_result.all():
        if task_id is not None and task.id != task_id:
            continue
        if campaign_id is not None and task.campaign_id != campaign_id:
            continue
        if task.id not in assignments_by_task:
            assignments_by_task[task.id] = (task, [])
        assignments_by_task[task.id][1].append(assignment)

    current_assignment_ids = [
        assignment.id
        for _, assignments in assignments_by_task.values()
        for assignment in assignments
    ]
    files = await _files_for_assignments(session, current_assignment_ids)
    archive_paths = {
        file.id: (
            f"files/{file.assignment_id}/"
            f"{file.id}-{_safe_archive_filename(file.original_name)}"
        )
        for file in files
    }
    files_by_assignment: dict[UUID, list[AssignmentResponseFile]] = {}
    for file in files:
        files_by_assignment.setdefault(file.assignment_id, []).append(file)

    task_exports = [
        _task_export_data(
            task,
            assignments,
            [
                file
                for assignment in assignments
                for file in files_by_assignment.get(assignment.id, [])
            ],
            archive_paths,
        )
        for task, assignments in assignments_by_task.values()
    ]
    if task_id is not None:
        if not task_exports:
            raise ConflictException(
                "No accepted responses are available for this export"
            )
        manifest = task_exports[0]
    else:
        manifest = {
            "campaign_id": str(campaign_id),
            "results": task_exports,
        }

    zip_files = [
        {
            "storage_path": file.storage_path,
            "archive_path": archive_paths[file.id],
            "size_bytes": file.size_bytes,
        }
        for file in files
    ]
    return manifest, zip_files


async def fetch_task_result(
    session: AsyncSession,
    task_id: UUID,
    user_id: UUID,
    new_only: bool = False,
) -> dict[str, Any]:
    payload, assignment_ids, _ = await fetch_task_export_bundle(
        session,
        task_id,
        user_id,
        new_only,
    )
    logger.info(
        "task_result_exported",
        task_id=str(task_id),
        user_id=str(user_id),
        result_count=len(assignment_ids),
    )
    return payload


async def fetch_campaign_result(
    session: AsyncSession,
    campaign_id: UUID,
    user_id: UUID,
    new_only: bool = False,
) -> dict[str, Any]:
    payload, assignment_ids, _ = await fetch_campaign_export_bundle(
        session,
        campaign_id,
        user_id,
        new_only,
    )
    logger.info(
        "campaign_result_exported",
        campaign_id=str(campaign_id),
        user_id=str(user_id),
        assignment_count=len(assignment_ids),
    )
    return payload
