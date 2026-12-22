from math import isfinite
from typing import Any
from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    BadRequestException,
)
from src.app.modules.tasks.models.AssignmentResponseFile import (
    AssignmentResponseFile,
)
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
    TaskAnswerType,
    TaskContentType,
)


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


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
            and all(isinstance(file_id, str) and _is_uuid(file_id) for file_id in value)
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
                raise BadRequestException(
                    "Annotation references an invalid item, file, or label"
                )
            item_ids.add(item_id)

            if (
                task.task_answer_type == TaskAnswerType.BOX_ANNOTATION
                and kind not in {"image_box", "video_track"}
            ) or (
                task.task_answer_type == TaskAnswerType.RANGE_ANNOTATION
                and kind not in {"audio_region", "video_region"}
            ):
                raise BadRequestException("Annotation kind does not match the response type")

            if kind == "image_box":
                if task.task_content_type != TaskContentType.IMAGE or not valid_box(
                    item.get("box")
                ):
                    raise BadRequestException("Invalid image rectangle annotation")
            elif kind in {"audio_region", "video_region"}:
                expected_content_type = (
                    TaskContentType.AUDIO
                    if kind == "audio_region"
                    else TaskContentType.VIDEO
                )
                start = item.get("start_seconds")
                end = item.get("end_seconds")
                text = item.get("text")
                if (
                    task.task_content_type != expected_content_type
                    or not valid_number(start)
                    or not valid_number(end)
                    or start < 0
                    or end <= start
                    or ("text" in item and not isinstance(text, str))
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
                    raise BadRequestException(
                        "Video track ends before its last keyframe"
                    )
            else:
                raise BadRequestException("Unsupported annotation type")

    if task.task_answer_type in {
        TaskAnswerType.ANNOTATION,
        TaskAnswerType.BOX_ANNOTATION,
        TaskAnswerType.RANGE_ANNOTATION,
    }:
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
                    raise BadRequestException(
                        f"Choose an option for question {question_id}"
                    )
            elif answer_type == "multiple_choice":
                if (
                    not isinstance(answer, list)
                    or not answer
                    or any(option not in question["options"] for option in answer)
                ):
                    raise BadRequestException(
                        f"Choose options for question {question_id}"
                    )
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
