import uuid
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Optional

from pydantic import EmailStr, field_validator
from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from app.modules.audit.models.QualityMetric import QualityMetric
    from app.modules.finance.models.Wallet import Wallet

    from ...campaigns.models.Campaigns import Campaign
    from ...tasks.models.TaskAssignments import TaskAssignment
    from .APIKeys import APIKey
    from .BackupCodes import BackupCode

USERNAME_PATTERN = r"^[a-zA-Z0-9_\-]+$"

def validate_password_strength(v: str) -> str:
    if not v:
        return v
    if len(v) < 12:
        raise ValueError("At least 12 characters long")
    if not any(c.isupper() for c in v):
        raise ValueError("Must contain at least one uppercase letter")
    if not any(c.islower() for c in v):
        raise ValueError("Must contain at least one lowercase letter")
    if not any(c.isdigit() for c in v):
        raise ValueError("Must conatin at least one special character")
    if not any(not c.isalnum() for c in v):
        raise ValueError("Must contain at least one digit")
    return v

class Role (str, Enum):
    REQUESTER = "requester"
    WORKER = "worker"
    AUDITOR = "auditor"

class UserBase(SQLModel):
    username: str = Field(index=True, unique=True, min_length=3, max_length=40, regex=USERNAME_PATTERN)
    email: EmailStr = Field(unique=True)

class User(UserBase, table=True):
    id: uuid.UUID = Field(default_factory= uuid.uuid4, primary_key=True)
    history_id: uuid.UUID = Field(default_factory=uuid.uuid4, unique=True, index=True)
    roles: list[Role] = Field(default_factory=lambda: [Role.WORKER], sa_column=Column(JSONB))
    is_activated: bool = Field(default = False)
    is_blocked: bool = Field(default=False)
    is_superuser: bool = Field(default=False)

    hashed_password: str = Field()
    email_blind_index: str

    totp_secret: str | None = Field(default=None)
    is_totp_enabled: bool = Field(default=False)

    avatar_url: str | None = Field(default=None)
    stripe_account_id: str | None = Field(default=None, unique=True, index=True)
    deletion_requested_at: datetime | None = Field(default=None, index=True)
    closure_confirmed: bool = Field(default=False)
    anonymized_at: datetime | None = Field(default=None)
    is_anonymized: bool = Field(default=False)

    backup_codes: list["BackupCode"] = Relationship(back_populates="user", sa_relationship_kwargs={"cascade": "all, delete-orphan"})
    api_keys: list["APIKey"] = Relationship(back_populates="owner")
    # profile: Optional["UserProfile"] = Relationship(back_populates="user", sa_relationship_kwargs={"uselist": False})
    # consents: List["UserConsent"] = Relationship(back_populates="user")
    wallet: Optional["Wallet"] = Relationship(back_populates="user", sa_relationship_kwargs={"uselist": False})
    quality_metric: Optional["QualityMetric"] = Relationship(back_populates="user", sa_relationship_kwargs={"uselist": False})
    campaigns: list["Campaign"] = Relationship(back_populates="requester")
    task_assignments: list["TaskAssignment"] = Relationship(back_populates="worker")

class UserCreate(UserBase):
    plain_password: str

    @field_validator("plain_password")
    @classmethod
    def check_password(cls, v):
        return validate_password_strength(v)

class UserRead(SQLModel):
    username: str
    email: str
    id: uuid.UUID
    roles: list[Role]
    is_superuser: bool
    is_activated: bool
    is_blocked: bool
    is_totp_enabled: bool

class UserUpdate(SQLModel):
    username: str | None = Field(default=None, min_length=3, max_length=40, regex=USERNAME_PATTERN)
    plain_password: str | None = None
    is_blocked: bool | None = None
    email: EmailStr | None = Field(default=None, unique=True)

    @field_validator("plain_password")
    @classmethod
    def check_password(cls, v):
        if v is not None:
            return validate_password_strength(v)
        return v


class UserAccessUpdate(SQLModel):
    role: Role

class NewPasswordModel(SQLModel):
    plain_password: str

    @field_validator("plain_password")
    @classmethod
    def check_password(cls, v):
        return validate_password_strength(v)
