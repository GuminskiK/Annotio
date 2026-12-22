import uuid
from datetime import datetime
from typing import Any

from sqlmodel import Field, SQLModel

from src.app.modules.tasks.models.TaskAssignments import TaskAssignmentStatus
from src.app.modules.tasks.models.Tasks import TaskAnswerType, TaskContentType

from .AssignmentResponseFile import AssignmentResponseFileRead


class TaskResourceView(SQLModel):
    id: uuid.UUID
    question_key: str | None
    original_name: str
    content_type: str | None
    url: str


class TaskAssignmentView(SQLModel):
    assignment_id: uuid.UUID
    task_id: uuid.UUID
    status: TaskAssignmentStatus
    expires_at: datetime
    task_content_type: TaskContentType
    task_answer_type: TaskAnswerType
    data_json: dict[str, Any]
    resource_files: list[TaskResourceView]
    draft_data_json: dict[str, Any] | None = None
    draft_updated_at: datetime | None = None
    result_data_json: dict[str, Any] | None = None
    result_files: list[AssignmentResponseFileRead] = Field(default_factory=list)


class TaskAssignmentDraftUpdate(SQLModel):
    draft_data_json: dict[str, Any]


class TaskAssignmentDraftRead(SQLModel):
    draft_updated_at: datetime


class TaskReserveRequest(SQLModel):
    task_id: uuid.UUID
