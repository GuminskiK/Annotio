import uuid
from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import BigInteger, CheckConstraint
from sqlmodel import Field, SQLModel


class FileUploadSession(SQLModel, table=True):
    __tablename__ = "fileuploadsession"
    __table_args__ = (
        CheckConstraint(
            "(purpose = 'task_resource' AND task_id IS NOT NULL AND assignment_id IS NULL) "
            "OR (purpose = 'assignment_response' AND task_id IS NULL AND assignment_id IS NOT NULL)",
            name="ck_fileuploadsession_target",
        ),
        CheckConstraint(
            "status IN ('pending', 'completed', 'aborted')",
            name="ck_fileuploadsession_status",
        ),
        CheckConstraint("size_bytes > 0", name="ck_fileuploadsession_size_positive"),
        CheckConstraint("part_size_bytes >= 5242880", name="ck_fileuploadsession_part_size"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    client_upload_id: uuid.UUID = Field(unique=True, index=True)
    purpose: str = Field(max_length=32)
    task_id: uuid.UUID | None = Field(default=None, foreign_key="task.id", index=True)
    assignment_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="taskassignment.id",
        index=True,
    )
    question_key: str | None = Field(default=None, max_length=100)
    storage_path: str = Field(unique=True, index=True)
    multipart_upload_id: str
    original_name: str
    content_type: str
    size_bytes: int = Field(gt=0, sa_type=BigInteger)
    part_size_bytes: int = Field(ge=5 * 1024 * 1024, sa_type=BigInteger)
    status: str = Field(default="pending", max_length=16, index=True)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        index=True,
    )
    expires_at: datetime = Field(index=True)
    completed_at: datetime | None = None


class FileUploadCreate(SQLModel):
    client_upload_id: uuid.UUID
    purpose: Literal["task_resource", "assignment_response"]
    task_id: uuid.UUID | None = None
    assignment_id: uuid.UUID | None = None
    question_key: str | None = Field(default=None, max_length=100)
    original_name: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)


class FileUploadRead(SQLModel):
    id: uuid.UUID
    purpose: str
    task_id: uuid.UUID | None
    assignment_id: uuid.UUID | None
    question_key: str | None
    original_name: str
    content_type: str
    size_bytes: int
    part_size_bytes: int
    status: str
    expires_at: datetime
    uploaded_parts: list[int]
    file_id: uuid.UUID | None = None


class UploadPartUrlRequest(SQLModel):
    part_numbers: list[int] = Field(min_length=1, max_length=32)


class UploadPartUrl(SQLModel):
    part_number: int
    url: str


class UploadPartUrlsRead(SQLModel):
    parts: list[UploadPartUrl]


class FileUploadResult(SQLModel):
    file_id: uuid.UUID
    original_name: str
    content_type: str
    size_bytes: int
    url: str | None = None
