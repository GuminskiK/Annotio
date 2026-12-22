from src.app.core.exceptions import (
    BadRequestException,
)
from src.app.modules.tasks.models.Tasks import (
    TaskAnswerType,
    TaskContentType,
    TaskCreate,
)


def _validate_task_definition(task: TaskCreate) -> None:
    is_questionnaire_answer = task.task_answer_type == TaskAnswerType.QUESTIONNAIRE
    is_questionnaire_content = task.task_content_type == TaskContentType.QUESTIONNAIRE
    if is_questionnaire_answer != is_questionnaire_content:
        raise BadRequestException(
            "Questionnaire content and response types must be used together"
        )

    annotation_content_types = {
        TaskAnswerType.ANNOTATION: {
            TaskContentType.IMAGE, TaskContentType.AUDIO, TaskContentType.VIDEO,
        },
        TaskAnswerType.BOX_ANNOTATION: {TaskContentType.IMAGE, TaskContentType.VIDEO},
        TaskAnswerType.RANGE_ANNOTATION: {TaskContentType.AUDIO, TaskContentType.VIDEO},
    }
    if task.task_answer_type in annotation_content_types:
        if task.task_content_type not in annotation_content_types[task.task_answer_type]:
            raise BadRequestException(
                "The annotation response type is incompatible with the content type"
            )
        labels = task.data_json.get("annotation_labels")
        if (
            not isinstance(labels, list)
            or not labels
            or len(labels) > 100
            or any(
                not isinstance(label, str) or not label.strip() or len(label) > 100
                for label in labels
            )
            or len(set(labels)) != len(labels)
        ):
            raise BadRequestException(
                "Annotation tasks need 1-100 unique labels of at most 100 characters"
            )
        return
    if task.task_answer_type in {
        TaskAnswerType.SINGLE_CHOICE,
        TaskAnswerType.MULTIPLE_CHOICE,
    }:
        options = task.data_json.get("options")
        if (
            not isinstance(options, list)
            or not options
            or any(
                not isinstance(option, str) or not option.strip() for option in options
            )
        ):
            raise BadRequestException("Choice tasks need answer options")
        return
    if task.task_answer_type != TaskAnswerType.QUESTIONNAIRE:
        return

    questions = task.data_json.get("questions")
    if not isinstance(questions, list) or not questions:
        raise BadRequestException("A questionnaire must contain at least one question")
    if len(questions) > 100:
        raise BadRequestException("A questionnaire may contain at most 100 questions")

    supported_types = {"text", "single_choice", "multiple_choice"}
    question_ids: set[str] = set()
    for question in questions:
        if not isinstance(question, dict):
            raise BadRequestException("Invalid questionnaire question")
        if (
            not isinstance(question.get("id"), str)
            or not question["id"]
            or question["id"] == "answer"
            or len(question["id"]) > 100
        ):
            raise BadRequestException("Every question needs an identifier")
        if question["id"] in question_ids:
            raise BadRequestException("Question identifiers must be unique")
        question_ids.add(question["id"])
        if (
            not isinstance(question.get("prompt"), str)
            or not question["prompt"].strip()
        ):
            raise BadRequestException("Every question needs a prompt")
        answer_type = question.get("answer_type")
        if not isinstance(answer_type, str) or answer_type not in supported_types:
            raise BadRequestException("Unsupported questionnaire answer type")
        if answer_type in {"single_choice", "multiple_choice"}:
            options = question.get("options")
            if (
                not isinstance(options, list)
                or not options
                or any(
                    not isinstance(option, str) or not option.strip()
                    for option in options
                )
            ):
                raise BadRequestException("Choice questions need answer options")


def _accepted_upload_type(content_type: str) -> bool:
    normalized_type = content_type.lower().split(";", maxsplit=1)[0].strip()
    return (
        normalized_type == "application/pdf"
        or normalized_type.startswith(("audio/", "video/"))
        or (normalized_type.startswith("image/") and normalized_type != "image/svg+xml")
    )


def _content_type_prefix(content_type: str) -> str:
    return content_type.lower().split("/", maxsplit=1)[0]


def _task_resource_type_matches(
    task_content_type: TaskContentType,
    content_type: str,
) -> bool:
    content_prefix = _content_type_prefix(content_type)
    if task_content_type == TaskContentType.QUESTIONNAIRE:
        return content_prefix in {"image", "video"}
    return (
        task_content_type != TaskContentType.TEXT
        and content_prefix == task_content_type.value
    )
