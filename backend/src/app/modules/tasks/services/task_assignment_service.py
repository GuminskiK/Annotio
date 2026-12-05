from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID

from fastapi import UploadFile

from sqlalchemy import desc, or_
from sqlmodel import func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    BadRequestException,
    TaskAlreadyReservedException,
    TaskAssignmentNotFoundException,
    TaskNotFoundException,
)
from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.AssignmentResponseFile import (
    AssignmentResponseFile,
    AssignmentResponseFileRead,
)
from src.app.modules.tasks.models.TaskAssignments import (
    TASK_SLOT_OCCUPYING_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType
from src.app.modules.tasks.models.TaskViews import TaskAssignmentView, TaskResourceView
from src.app.modules.tasks.services.task_crud import _read_task_upload

logger = get_logger(__name__)


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


async def reserve_task(
    session: AsyncSession,
    task_id: UUID,
    worker_id: UUID,
) -> TaskAssignment:
    
    task_result = await session.exec(
        select(Task)
        .where(Task.id == task_id)
        .with_for_update()
    )

    task = task_result.one_or_none()

    if task is None:
        logger.warning("task_reservation_failed_task_not_found", task_id=str(task_id), worker_id=str(worker_id))
        raise TaskNotFoundException()

    existing_result = await session.exec(
        select(TaskAssignment)
        .where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.worker_id == worker_id,
            TaskAssignment.status == TaskAssignmentStatus.RESERVED,
            TaskAssignment.expires_at > func.now(),
        )
        .order_by(desc(TaskAssignment.reserved_at))
        .limit(1)
    )
    existing_assignment = existing_result.one_or_none()
    if existing_assignment is not None:
        logger.info(
            "task_reservation_reused",
            assignment_id=str(existing_assignment.id),
            task_id=str(task_id),
            worker_id=str(worker_id),
        )
        return existing_assignment

    if task.max_assignments_per_worker is not None:
        worker_assignments_result = await session.exec(
            select(func.count())
            .select_from(TaskAssignment)
            .where(
                TaskAssignment.task_id == task_id,
                TaskAssignment.worker_id == worker_id,
                TaskAssignment.status != TaskAssignmentStatus.EXPIRED,
                or_(
                    TaskAssignment.status != TaskAssignmentStatus.RESERVED,
                    TaskAssignment.expires_at > func.now(),
                ),
            )
        )
        if worker_assignments_result.one() >= task.max_assignments_per_worker:
            raise BadRequestException("You have reached the execution limit for this task")

    count_result = await session.exec(
        select(func.count())
        .select_from(TaskAssignment)
        .where(
            TaskAssignment.task_id == task_id,
            cast(Any, TaskAssignment.status).in_(TASK_SLOT_OCCUPYING_STATUSES),
            or_(
                TaskAssignment.status != TaskAssignmentStatus.RESERVED,
                TaskAssignment.expires_at > func.now(),
            ),
        )
    )
    active_count = count_result.one()

    if active_count >= task.required_assignments:
        logger.warning(
            "task_reservation_failed_no_slots",
            task_id=str(task_id),
            worker_id=str(worker_id),
            active_count=active_count,
            required_assignments=task.required_assignments,
        )
        raise TaskAlreadyReservedException()

    assignment = TaskAssignment(
        task_id=task_id,
        worker_id=worker_id,
        task_title=str(task.data_json.get("instruction") or "Task bez tytułu"),
        status=TaskAssignmentStatus.RESERVED,
        reserved_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=task.time_limit_minutes),
    )

    session.add(assignment)
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "task_reserved",
        assignment_id=str(assignment.id),
        task_id=str(task_id),
        worker_id=str(worker_id),
        expires_at=assignment.expires_at.isoformat(),
    )

    return assignment

async def fetch_task_assignment_by_token(
    session: AsyncSession,
    token: str,
    user_id: UUID
) -> TaskAssignment:
    result = await session.exec(
        select(TaskAssignment)
        .where(
            TaskAssignment.token == token,
            TaskAssignment.worker_id == user_id,
            TaskAssignment.expires_at > func.now()
        )
    )
    assignment = result.one_or_none()
    if assignment is None:
        logger.warning("task_assignment_fetch_failed_token", user_id=str(user_id))
        raise TaskAssignmentNotFoundException()
    return assignment

async def submit_task_assignment(
    session: AsyncSession,
    token: str,
    user_id: UUID,
    result_data_json: dict
) -> TaskAssignment:
    assignment = await fetch_task_assignment_by_token(session, token, user_id)

    if assignment.status != TaskAssignmentStatus.RESERVED:
        logger.warning(
            "task_assignment_submit_invalid_status",
            assignment_id=str(assignment.id),
            worker_id=str(user_id),
            status=assignment.status.value,
        )
        raise TaskNotFoundException()

    task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
    task = task_result.one_or_none()
    if task is None:
        raise TaskNotFoundException()
    await _validate_assignment_answer(session, assignment, task, result_data_json)

    assignment.status = TaskAssignmentStatus.SUBMITTED
    assignment.result_data_json = result_data_json
    assignment.submitted_at = datetime.now(timezone.utc)

    session.add(assignment)
    await session.commit()
    await session.refresh(assignment)
    logger.info(
        "task_assignment_submitted",
        assignment_id=str(assignment.id),
        task_id=str(assignment.task_id),
        worker_id=str(user_id),
    )

    return assignment


async def upload_assignment_response_file(
    session: AsyncSession,
    assignment_id: UUID,
    user_id: UUID,
    question_key: str,
    file: UploadFile,
) -> AssignmentResponseFileRead:
    assignment_result = await session.exec(
        select(TaskAssignment).where(
            TaskAssignment.id == assignment_id,
            TaskAssignment.worker_id == user_id,
        ).with_for_update()
    )
    assignment = assignment_result.one_or_none()
    if assignment is None or assignment.status != TaskAssignmentStatus.RESERVED:
        raise TaskAssignmentNotFoundException()
    expires_at = assignment.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        raise TaskAssignmentNotFoundException()

    task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
    task = task_result.one_or_none()
    if task is None:
        raise TaskNotFoundException()
    if question_key != "answer":
        questions = task.data_json.get("questions", [])
        if (
            task.task_answer_type != TaskAnswerType.QUESTIONNAIRE
            or not any(
                isinstance(question, dict)
                and question.get("id") == question_key
                and question.get("answer_type") == "file"
                for question in questions
            )
        ):
            raise BadRequestException("This question does not accept file answers")
    elif task.task_answer_type != TaskAnswerType.FILE:
        raise BadRequestException("This task does not accept file answers")

    data, content_type, filename = await _read_task_upload(file)
    if len(data) == 0:
        raise BadRequestException("Uploaded files cannot be empty")

    existing_files_result = await session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.assignment_id == assignment_id
        )
    )
    existing_files = list(existing_files_result.all())
    if sum(
        response_file.question_key == question_key
        for response_file in existing_files
    ) >= 10:
        raise BadRequestException("A maximum of 10 files is allowed for each answer")
    if (
        sum(response_file.size_bytes for response_file in existing_files) + len(data)
        > settings.MAX_ASSIGNMENT_RESPONSE_SIZE_BYTES
    ):
        raise BadRequestException("The assignment response file limit has been reached")

    storage_path = await object_storage.upload(
        data,
        filename,
        content_type,
        prefix="assignment-responses",
    )
    response_file = AssignmentResponseFile(
        assignment_id=assignment_id,
        question_key=question_key,
        storage_path=storage_path,
        original_name=filename,
        content_type=content_type,
        size_bytes=len(data),
    )
    committed = False
    try:
        session.add(response_file)
        await session.commit()
        committed = True
        await session.refresh(response_file)
    finally:
        if not committed:
            await session.rollback()
            await object_storage.delete(storage_path)

    return AssignmentResponseFileRead(
        id=response_file.id,
        question_key=response_file.question_key,
        original_name=response_file.original_name,
        content_type=response_file.content_type,
        size_bytes=response_file.size_bytes,
        url=f"/api/task_assignments/{assignment_id}/response-files/{response_file.id}",
    )


async def _validate_assignment_answer(
    session: AsyncSession,
    assignment: TaskAssignment,
    task: Task,
    result_data_json: dict[str, Any],
) -> None:
    def valid_file_ids(value: Any) -> bool:
        return (
            isinstance(value, list)
            and bool(value)
            and all(
                isinstance(file_id, str)
                and _is_uuid(file_id)
                for file_id in value
            )
        )

    async def has_uploaded_files(value: Any, question_key: str) -> bool:
        if not valid_file_ids(value):
            return False
        file_ids = [UUID(file_id) for file_id in value]
        files_result = await session.exec(
            select(AssignmentResponseFile).where(
                AssignmentResponseFile.assignment_id == assignment.id,
                AssignmentResponseFile.question_key == question_key,
                AssignmentResponseFile.id.in_(file_ids),
            )
        )
        return len(files_result.all()) == len(set(file_ids))

    if task.task_answer_type == TaskAnswerType.FILE:
        if not await has_uploaded_files(result_data_json.get("answer"), "answer"):
            raise BadRequestException("Upload at least one answer file")
        return

    if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
        answers = result_data_json.get("answers")
        questions = task.data_json.get("questions", [])
        if not isinstance(answers, dict):
            raise BadRequestException("Questionnaire answers are required")
        for question in questions:
            question_id = question["id"]
            answer = answers.get(question_id)
            answer_type = question["answer_type"]
            if answer_type == "file":
                if not await has_uploaded_files(answer, question_id):
                    raise BadRequestException(f"Upload a file for question {question_id}")
            elif answer_type == "text":
                if not isinstance(answer, str) or not answer.strip():
                    raise BadRequestException(f"Answer question {question_id}")
            elif answer_type == "single_choice":
                if answer not in question["options"]:
                    raise BadRequestException(f"Choose an option for question {question_id}")
            elif answer_type == "multiple_choice":
                if (
                    not isinstance(answer, list)
                    or not answer
                    or any(option not in question["options"] for option in answer)
                ):
                    raise BadRequestException(f"Choose options for question {question_id}")
        return

    answer = result_data_json.get("answer")
    if task.task_answer_type == TaskAnswerType.TEXT:
        if not isinstance(answer, str) or not answer.strip():
            raise BadRequestException("Enter an answer")
    elif task.task_answer_type == TaskAnswerType.SINGLE_CHOICE:
        if answer not in task.data_json.get("options", []):
            raise BadRequestException("Choose a valid answer option")
    elif task.task_answer_type == TaskAnswerType.MULTIPLE_CHOICE:
        options = task.data_json.get("options", [])
        if (
            not isinstance(answer, list)
            or not answer
            or any(option not in options for option in answer)
        ):
            raise BadRequestException("Choose at least one valid answer option")

async def change_status(
    session: AsyncSession,
    assignment_id: UUID,
    old_status: TaskAssignmentStatus,
    new_status: TaskAssignmentStatus,
    commit: bool = True,
) -> TaskAssignment:
    result = await session.exec(
        select(TaskAssignment)
        .where(TaskAssignment.id == assignment_id)
        .with_for_update()
    )
    assignment = result.one_or_none()

    if assignment is None:
        logger.warning("task_assignment_status_failed_not_found", assignment_id=str(assignment_id))
        raise TaskAssignmentNotFoundException()

    if assignment.status != old_status:
        logger.warning(
            "task_assignment_status_transition_invalid",
            assignment_id=str(assignment_id),
            old_status=old_status.value,
            actual_status=assignment.status.value,
            new_status=new_status.value,
        )
        raise TaskNotFoundException()

    assignment.status = new_status
    if new_status == TaskAssignmentStatus.SUBMITTED:
        assignment.submitted_at = datetime.now(timezone.utc)
    elif new_status == TaskAssignmentStatus.REJECTED_PENDING:
        assignment.rejected_at = datetime.now(timezone.utc)
    elif new_status == TaskAssignmentStatus.REJECTED:
        assignment.rejected_at = assignment.rejected_at or datetime.now(timezone.utc)

    session.add(assignment)
    if commit:
        await session.commit()
        await session.refresh(assignment)
    logger.info(
        "task_assignment_status_changed",
        assignment_id=str(assignment.id),
        task_id=str(assignment.task_id),
        worker_id=str(assignment.worker_id),
        old_status=old_status.value,
        new_status=new_status.value,
    )

    return assignment


async def fetch_task_assignment_view(
    session: AsyncSession,
    assignment_id: UUID,
    user_id: UUID | None,
    resource_id: UUID | None = None,
):
    conditions = [TaskAssignment.id == assignment_id]
    if user_id is not None:
        conditions.append(TaskAssignment.worker_id == user_id)
    assignment_result = await session.exec(select(TaskAssignment).where(*conditions))
    assignment = assignment_result.one_or_none()
    if assignment is None:
        raise TaskAssignmentNotFoundException()

    task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
    task = task_result.one_or_none()
    if task is None:
        raise TaskNotFoundException()

    resources_result = await session.exec(
        select(ResourceFile).where(ResourceFile.task_id == task.id)
    )
    resources = list(resources_result.all())
    if resource_id is not None:
        resource = next((item for item in resources if item.id == resource_id), None)
        return resource.storage_path if resource else None

    response_files_result = await session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.assignment_id == assignment.id
        )
    )
    response_files = list(response_files_result.all())

    return TaskAssignmentView(
        assignment_id=assignment.id,
        task_id=task.id,
        status=assignment.status,
        expires_at=assignment.expires_at,
        task_content_type=task.task_content_type,
        task_answer_type=task.task_answer_type,
        data_json=task.data_json,
        resource_files=[
            TaskResourceView(
                id=resource.id,
                original_name=resource.original_name,
                url=f"/api/task_assignments/{assignment.id}/files/{resource.id}",
            )
            for resource in resources
        ],
        result_data_json=assignment.result_data_json,
        result_files=[
            AssignmentResponseFileRead(
                id=response_file.id,
                question_key=response_file.question_key,
                original_name=response_file.original_name,
                content_type=response_file.content_type,
                size_bytes=response_file.size_bytes,
                url=f"/api/task_assignments/{assignment.id}/response-files/{response_file.id}",
            )
            for response_file in response_files
        ],
    )