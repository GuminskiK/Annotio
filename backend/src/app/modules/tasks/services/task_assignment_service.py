from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Any, cast
from uuid import UUID

from sqlalchemy import desc, or_
from sqlmodel import func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    BadRequestException,
    TaskAlreadyReservedException,
    TaskAssignmentNotFoundException,
    TaskNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.AssignmentResponseFile import (
    AssignmentResponseFile,
    AssignmentResponseFileRead,
)
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TASK_SLOT_OCCUPYING_STATUSES,
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
    TaskAnswerType,
    TaskContentType,
)
from src.app.modules.tasks.models.TaskViews import TaskAssignmentView, TaskResourceView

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
    campaign_result = await session.exec(
        select(Campaign)
        .join(Task, Task.campaign_id == Campaign.id)
        .where(Task.id == task_id)
        .with_for_update()
    )
    campaign = campaign_result.one_or_none()
    if (
        campaign is None
        or campaign.status != CampaignStatus.ACTIVE
        or campaign.pause_requested_at is not None
    ):
        logger.warning(
            "task_reservation_failed_campaign_not_active",
            task_id=str(task_id),
            worker_id=str(worker_id),
        )
        raise TaskNotFoundException()

    task_result = await session.exec(
        select(Task)
        .where(Task.id == task_id)
        .with_for_update()
    )

    task = task_result.one_or_none()

    if task is None or not task.active:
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
        worker_history_id=(
            await session.exec(select(User.history_id).where(User.id == worker_id))
        ).one(),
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

def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


async def _fetch_active_worker_assignment(
    session: AsyncSession,
    assignment_id: UUID,
    user_id: UUID,
) -> TaskAssignment:
    result = await session.exec(
        select(TaskAssignment)
        .where(
            TaskAssignment.id == assignment_id,
            TaskAssignment.worker_id == user_id,
        )
        .with_for_update()
    )
    assignment = result.one_or_none()
    if (
        assignment is None
        or assignment.status != TaskAssignmentStatus.RESERVED
        or _as_utc(assignment.expires_at) <= datetime.now(timezone.utc)
    ):
        raise TaskAssignmentNotFoundException()
    return assignment


async def save_task_assignment_draft(
    session: AsyncSession,
    assignment_id: UUID,
    user_id: UUID,
    draft_data_json: dict[str, Any],
) -> TaskAssignment:
    assignment = await _fetch_active_worker_assignment(
        session,
        assignment_id,
        user_id,
    )
    assignment.draft_data_json = draft_data_json
    assignment.draft_updated_at = datetime.now(timezone.utc)
    session.add(assignment)
    await session.commit()
    await session.refresh(assignment)
    return assignment


async def submit_task_assignment(
    session: AsyncSession,
    assignment_id: UUID,
    user_id: UUID,
    result_data_json: dict
) -> TaskAssignment:
    assignment = await _fetch_active_worker_assignment(
        session,
        assignment_id,
        user_id,
    )

    task_result = await session.exec(select(Task).where(Task.id == assignment.task_id))
    task = task_result.one_or_none()
    if task is None:
        raise TaskNotFoundException()
    await _validate_assignment_answer(session, assignment, task, result_data_json)

    assignment.status = TaskAssignmentStatus.SUBMITTED
    assignment.result_data_json = result_data_json
    assignment.draft_data_json = None
    assignment.draft_updated_at = None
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

    def valid_number(value: Any) -> bool:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return False
        try:
            return isfinite(float(value))
        except OverflowError:
            return False

    def valid_box(value: Any) -> bool:
        if not isinstance(value, dict):
            return False
        x = value.get("x")
        y = value.get("y")
        width = value.get("width")
        height = value.get("height")
        return (
            all(valid_number(number) for number in (x, y, width, height))
            and 0 <= x < 1
            and 0 <= y < 1
            and 0 < width <= 1
            and 0 < height <= 1
            and x + width <= 1
            and y + height <= 1
        )

    async def validate_annotation(value: Any) -> None:
        if (
            not isinstance(value, dict)
            or value.get("version") != 1
            or not isinstance(value.get("items"), list)
            or not value["items"]
            or len(value["items"]) > 5000
        ):
            raise BadRequestException("A valid annotation result is required")

        resources_result = await session.exec(
            select(ResourceFile.id).where(ResourceFile.task_id == task.id)
        )
        resource_ids = {str(resource_id) for resource_id in resources_result.all()}
        configured_labels = task.data_json.get("annotation_labels")
        labels = (
            {label for label in configured_labels if isinstance(label, str)}
            if isinstance(configured_labels, list)
            else set()
        )
        item_ids: set[str] = set()

        for item in value["items"]:
            if not isinstance(item, dict):
                raise BadRequestException("Invalid annotation item")
            item_id = item.get("id")
            resource_id = item.get("resource_id")
            label = item.get("label")
            kind = item.get("kind")
            if (
                not isinstance(item_id, str)
                or not item_id
                or len(item_id) > 100
                or item_id in item_ids
                or not isinstance(resource_id, str)
                or resource_id not in resource_ids
                or not isinstance(label, str)
                or label not in labels
                or not isinstance(kind, str)
            ):
                raise BadRequestException("Annotation references an invalid item, file, or label")
            item_ids.add(item_id)

            if kind == "image_box":
                if task.task_content_type != TaskContentType.IMAGE or not valid_box(item.get("box")):
                    raise BadRequestException("Invalid image rectangle annotation")
            elif kind in {"audio_region", "video_region"}:
                expected_content_type = (
                    TaskContentType.AUDIO
                    if kind == "audio_region"
                    else TaskContentType.VIDEO
                )
                start = item.get("start_seconds")
                end = item.get("end_seconds")
                if (
                    task.task_content_type != expected_content_type
                    or not valid_number(start)
                    or not valid_number(end)
                    or start < 0
                    or end <= start
                ):
                    raise BadRequestException("Invalid media time range annotation")
            elif kind == "video_track":
                keyframes = item.get("keyframes")
                interpolation = item.get("interpolation")
                end = item.get("end_seconds")
                if (
                    task.task_content_type != TaskContentType.VIDEO
                    or not isinstance(interpolation, str)
                    or interpolation not in {"hold", "linear"}
                    or not isinstance(keyframes, list)
                    or not 1 <= len(keyframes) <= 1000
                    or not valid_number(end)
                ):
                    raise BadRequestException("Invalid video track annotation")
                previous_time = -1.0
                for keyframe in keyframes:
                    time_seconds = (
                        keyframe.get("time_seconds")
                        if isinstance(keyframe, dict)
                        else None
                    )
                    if (
                        not valid_number(time_seconds)
                        or time_seconds < 0
                        or time_seconds <= previous_time
                        or time_seconds > end
                        or not valid_box(keyframe.get("box"))
                    ):
                        raise BadRequestException("Invalid video track keyframe")
                    previous_time = time_seconds
                if end < previous_time:
                    raise BadRequestException("Video track ends before its last keyframe")
            else:
                raise BadRequestException("Unsupported annotation type")

    if task.task_answer_type == TaskAnswerType.ANNOTATION:
        await validate_annotation(result_data_json.get("annotation"))
        return

    if task.task_answer_type == TaskAnswerType.FILE:
        if not await has_uploaded_files(result_data_json.get("answer"), "answer"):
            raise BadRequestException("Upload at least one answer file")
        return

    if task.task_answer_type == TaskAnswerType.QUESTIONNAIRE:
        answers = result_data_json.get("answers")
        questions = task.data_json.get("questions", [])
        if not isinstance(answers, dict):
            raise BadRequestException("Questionnaire answers are required")
        question_ids = {question["id"] for question in questions}
        if set(answers) != question_ids:
            raise BadRequestException("Answers must match the questionnaire questions")
        for question in questions:
            question_id = question["id"]
            answer = answers.get(question_id)
            answer_type = question["answer_type"]
            if answer_type == "text":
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
            else:
                raise BadRequestException(
                    f"Unsupported questionnaire answer type for question {question_id}"
                )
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
                content_type=resource.content_type,
                url=f"/api/task_assignments/{assignment.id}/files/{resource.id}",
            )
            for resource in resources
        ],
        draft_data_json=(
            assignment.draft_data_json
            if user_id is not None and assignment.worker_id == user_id
            else None
        ),
        draft_updated_at=(
            assignment.draft_updated_at
            if user_id is not None and assignment.worker_id == user_id
            else None
        ),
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