import uuid
from datetime import datetime, timezone
from enum import Enum

from pydantic import field_validator, model_validator
from sqlmodel import Field, SQLModel
from src.app.modules.auth.models.Users import Role


class NotificationTarget(str, Enum):
    USER = "user"
    ROLE = "role"
    ALL = "all"


class Notification(SQLModel, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    recipient_user_id: uuid.UUID = Field(
        foreign_key="user.id",
        index=True,
        ondelete="CASCADE",
    )
    sender_user_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="user.id",
        ondelete="SET NULL",
    )
    message: str = Field(max_length=5000)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), index=True)
    read_at: datetime | None = None


class NotificationSendRequest(SQLModel):
    target: NotificationTarget
    message: str = Field(min_length=1, max_length=5000)
    user_id: uuid.UUID | None = None
    role: Role | None = None

    @field_validator("message")
    @classmethod
    def validate_message(cls, message: str) -> str:
        message = message.strip()
        if not message:
            raise ValueError("Message cannot be blank")
        return message

    @model_validator(mode="after")
    def validate_target(self):
        if self.target == NotificationTarget.USER and self.user_id is None:
            raise ValueError("user_id is required for a user target")
        if self.target == NotificationTarget.ROLE and self.role is None:
            raise ValueError("role is required for a role target")
        return self


class NotificationRead(SQLModel):
    id: uuid.UUID
    message: str
    created_at: datetime
    read_at: datetime | None


class NotificationSendResult(SQLModel):
    recipient_count: int
