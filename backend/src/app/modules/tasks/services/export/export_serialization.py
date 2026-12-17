import re
from typing import Any
from uuid import UUID


from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType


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
