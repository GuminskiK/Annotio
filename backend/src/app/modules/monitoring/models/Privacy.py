import uuid
from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


class PrivacyJobRun(SQLModel, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    job_name: str = Field(index=True)
    status: str
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), index=True)
    completed_at: datetime | None = None
    processed_count: int = Field(default=0)
    error_type: str | None = None


class PrivacyJobRunRead(SQLModel):
    id: uuid.UUID
    job_name: str
    status: str
    started_at: datetime
    completed_at: datetime | None
    processed_count: int
    error_type: str | None


class FileAccessRead(SQLModel):
    file_id: uuid.UUID
    user_id: uuid.UUID | None
    username: str | None = None
    timestamp: datetime


class PrivacyMonitoringRead(SQLModel):
    task_retention_days: int
    account_anonymization_delay_days: int
    pending_account_anonymizations: int
    pending_account_closures: int
    pending_campaign_retention: int
    recent_runs: list[PrivacyJobRunRead]
    recent_file_accesses: list[FileAccessRead]
