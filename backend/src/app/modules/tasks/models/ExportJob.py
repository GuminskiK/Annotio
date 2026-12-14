import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, DateTime, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class ExportJob(SQLModel, table=True):
    __table_args__ = (
        CheckConstraint(
            "(task_id IS NOT NULL AND campaign_id IS NULL) OR "
            "(task_id IS NULL AND campaign_id IS NOT NULL)",
            name="ck_exportjob_single_scope",
        ),
        CheckConstraint(
            "progress_percentage >= 0 AND progress_percentage <= 100",
            name="ck_exportjob_progress_range",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    task_id: uuid.UUID | None = Field(default=None, foreign_key="task.id", index=True)
    campaign_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="campaign.id",
        index=True,
    )
    new_only: bool = Field(default=False)
    status: str = Field(default="QUEUED", sa_type=String(20), index=True)
    progress_percentage: int = Field(default=0)
    assignment_ids_json: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False),
    )
    storage_path: str | None = None
    size_bytes: int | None = None
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_type=DateTime(timezone=True),
        index=True,
    )
    expires_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
    )
    downloaded_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
    )
    error_message: str | None = None


class ExportJobRead(SQLModel):
    id: uuid.UUID
    task_id: uuid.UUID | None
    campaign_id: uuid.UUID | None
    new_only: bool
    status: str
    progress_percentage: int
    size_bytes: int | None
    created_at: datetime
    expires_at: datetime | None
    downloaded_at: datetime | None
    error_message: str | None
