import uuid
from datetime import datetime, timezone

from sqlalchemy import BigInteger, CheckConstraint
from sqlmodel import Field, SQLModel


class AssignmentResponseFile(SQLModel, table=True):
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="ck_assignmentresponsefile_size_positive"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    assignment_id: uuid.UUID = Field(
        foreign_key="taskassignment.id",
        index=True,
    )
    question_key: str = Field(max_length=100)
    storage_path: str
    original_name: str
    content_type: str
    size_bytes: int = Field(gt=0, sa_type=BigInteger)
    uploaded_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


class AssignmentResponseFileRead(SQLModel):
    id: uuid.UUID
    question_key: str
    original_name: str
    content_type: str
    size_bytes: int
    url: str
