import uuid
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import Column
from sqlmodel import Field, Relationship, SQLModel

from .encrypted_json import EncryptedAssignmentJSON

if TYPE_CHECKING:
    from ...auth.models.Users import User
    from .Tasks import Task

class TaskAssignmentStatus(str, Enum):
    RESERVED = "RESERVED"
    SUBMITTED = "SUBMITTED"
    ACCEPTED = "ACCEPTED"
    REJECTED_PENDING = "REJECTED_PENDING"
    REJECTED = "REJECTED"
    DISPUTED = "DISPUTED"
    EXPIRED = "EXPIRED"


TASK_SLOT_OCCUPYING_STATUSES = (
    TaskAssignmentStatus.RESERVED,
    TaskAssignmentStatus.SUBMITTED,
    TaskAssignmentStatus.ACCEPTED,
    TaskAssignmentStatus.REJECTED_PENDING,
    TaskAssignmentStatus.DISPUTED,
)
OPEN_ASSIGNMENT_STATUSES = (
    TaskAssignmentStatus.RESERVED,
    TaskAssignmentStatus.SUBMITTED,
    TaskAssignmentStatus.REJECTED_PENDING,
    TaskAssignmentStatus.DISPUTED,
)


class TaskAssignmentBase(SQLModel):
    task_id: uuid.UUID = Field(foreign_key="task.id", index=True)
    worker_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: TaskAssignmentStatus = Field(default=TaskAssignmentStatus.RESERVED)
    expires_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc) + timedelta(minutes=30))
    result_data_json: dict[str, Any] | None = Field(
        default=None, sa_column=Column(EncryptedAssignmentJSON("result"))
    )

class TaskAssignment(TaskAssignmentBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    task_id: uuid.UUID | None = Field(default=None, foreign_key="task.id", index=True)
    worker_id: uuid.UUID | None = Field(default=None, foreign_key="user.id", index=True)
    worker_history_id: uuid.UUID | None = Field(default=None, index=True)
    platform_payout: bool = Field(default=False)
    task_title: str | None = Field(default=None)
    reserved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    draft_data_json: dict[str, Any] | None = Field(
        default=None, sa_column=Column(EncryptedAssignmentJSON("draft"))
    )
    draft_updated_at: datetime | None = Field(default=None)
    downloaded: bool = Field(default=False, index=True)
    submitted_at: datetime | None = None
    rejected_at: datetime | None = None
    quality_processed_at: datetime | None = None
    task: Optional["Task"] = Relationship(back_populates="assignments")
    worker: Optional["User"] = Relationship(back_populates="task_assignments")

class TaskAssignmentRead(TaskAssignmentBase):
    id: uuid.UUID
    task_id: uuid.UUID | None
    worker_id: uuid.UUID | None
    reserved_at: datetime
    submitted_at: datetime | None
    rejected_at: datetime | None
    quality_processed_at: datetime | None


class TaskAssignmentSafeRead(SQLModel):
    id: uuid.UUID
    task_id: uuid.UUID | None
    worker_id: uuid.UUID | None
    task_title: str | None
    status: TaskAssignmentStatus
    expires_at: datetime
    reserved_at: datetime
    submitted_at: datetime | None
    rejected_at: datetime | None
    quality_processed_at: datetime | None


class AssignmentHistoryRead(SQLModel):
    id: uuid.UUID
    task_id: uuid.UUID | None
    task_title: str
    status: TaskAssignmentStatus
    expires_at: datetime
    reserved_at: datetime
    submitted_at: datetime | None
    rejected_at: datetime | None
    rejection_reason: str | None
    dispute_id: uuid.UUID | None
    dispute_status: str | None
    dispute_reason: str | None


class AssignmentStats(SQLModel):
    total: int
    active: int
    completed: int
    disputed: int
    rejected: int
    expired: int


class AuditorReviewQueueItem(SQLModel):
    assignment_id: uuid.UUID
    task_id: uuid.UUID
    campaign_id: uuid.UUID
    campaign_title: str
    instruction: str
    submitted_at: datetime | None
    auto_accept_at: datetime | None


class AdminDisputeQueueItem(SQLModel):
    assignment_id: uuid.UUID
    task_id: uuid.UUID
    task_title: str
    campaign_title: str
    submitted_at: datetime | None
    rejection_reason: str | None
    worker_reason: str