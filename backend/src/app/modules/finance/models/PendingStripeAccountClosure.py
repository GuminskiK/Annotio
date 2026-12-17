import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime
from sqlmodel import Field, SQLModel


class PendingStripeAccountClosure(SQLModel, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    encrypted_account_id: str
    failure_count: int = Field(default=0)
    last_error: str | None = None
    next_attempt_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    waiting_since: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    error_alerted: bool = Field(default=False)
    waiting_alerted: bool = Field(default=False)
    payout_alerted: bool = Field(default=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
