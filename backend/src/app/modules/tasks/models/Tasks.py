import uuid
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, Column, Integer
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, Relationship, SQLModel
from src.app.core.config import settings

if TYPE_CHECKING:
    from ...campaigns.models.Campaigns import Campaign
    from .ResourceFile import ResourceFile
    from .TaskAssignments import TaskAssignment

class TaskContentType (Enum):
    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    QUESTIONNAIRE = "questionnaire"

class TaskAnswerType (Enum):
    TEXT = "text"
    SINGLE_CHOICE = "single_choice"
    MULTIPLE_CHOICE = "multiple_choice"
    FILE = "file"
    QUESTIONNAIRE = "questionnaire"
    ANNOTATION = "annotation"
    BOX_ANNOTATION = "box_annotation"
    RANGE_ANNOTATION = "range_annotation"

class TaskBase(SQLModel):
    campaign_id: uuid.UUID = Field(foreign_key="campaign.id", index=True)
    data_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB))
    reward: Decimal = Field(default=0, ge=settings.MIN_REWARD_AMOUNT, max_digits=10, decimal_places=2)
    required_assignments: int = Field(default=1, ge=1)
    # Explicit None disables the worker limit; do not replace it with the default.
    max_assignments_per_worker: int | None = Field(
        default=1,
        gt=0,
        sa_type=Integer().evaluates_none(),
    )
    time_limit_minutes: int = Field(default=30, ge=settings.MIN_TASK_TIME_LIMIT_MINUTES)

    task_content_type: TaskContentType = Field(default=TaskContentType.TEXT)
    task_answer_type: TaskAnswerType = Field(default=TaskAnswerType.TEXT)

    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)


class Task(TaskBase, table=True):
    __table_args__ = (
        CheckConstraint("reward >= 0", name="ck_task_reward_non_negative"),
        CheckConstraint(
            "required_assignments >= 1",
            name="ck_task_required_assignments_positive",
        ),
        CheckConstraint(
            "max_assignments_per_worker IS NULL OR max_assignments_per_worker > 0",
            name="ck_task_worker_execution_limit_positive",
        ),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    active: bool = Field(default=True, index=True)
    campaign: "Campaign" = Relationship(back_populates="tasks")
    resource_files: list["ResourceFile"] = Relationship(back_populates="task")
    assignments: list["TaskAssignment"] = Relationship(back_populates="task")

class TaskCreate(TaskBase):
    owner_id: uuid.UUID | None = None
    source_task_id: uuid.UUID | None = None
    source_resource_ids: list[uuid.UUID] | None = None


class TaskBulkCreate(TaskCreate):
    file_count: int = Field(gt=0, le=settings.MAX_TASK_UPLOAD_FILES)


class TaskRead(TaskBase):
    id: uuid.UUID
    active: bool


class TaskListItem(TaskRead):
    campaign_title: str


class TaskPage(SQLModel):
    items: list[TaskListItem]
    total: int
    page: int
    page_size: int
    pages: int


class TaskUpdate(SQLModel):
    data_json: dict[str, Any] | None = None
    reward: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    required_assignments: int | None = Field(default=None, ge=1)
    time_limit_minutes: int | None = Field(
        default=None,
        ge=settings.MIN_TASK_TIME_LIMIT_MINUTES,
    )
    max_assignments_per_worker: int | None = Field(default=None, gt=0)
    task_content_type: TaskContentType | None = None
    task_answer_type: TaskAnswerType | None = None
