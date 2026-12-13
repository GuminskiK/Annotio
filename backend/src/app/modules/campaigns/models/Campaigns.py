import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint
from sqlmodel import Field, Relationship, SQLModel
from src.app.core.config import settings
from src.app.modules.tasks.models.Stats import CampaignStats

if TYPE_CHECKING:
    from ...auth.models.Users import User
    from ...tasks.models.Tasks import Task

class CampaignStatus(Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    ENDING = "ending"
    FINISHED = "finished"

class CampaignBase(SQLModel):
    requester_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    title: str
    description: str
    auto_accept_delay_hours: int = Field(
        default=settings.AUTO_ACCEPT_DELAY_HOURS,
        ge=0,
        le=settings.MAX_AUTO_ACCEPT_DELAY_HOURS,
    )
    

class Campaign(CampaignBase, table = True):
    __table_args__ = (
        CheckConstraint(
            "auto_accept_delay_hours >= 0",
            name="ck_campaign_auto_accept_delay_non_negative",
        ),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    requester: "User" = Relationship(back_populates="campaigns")
    tasks: list["Task"] = Relationship(back_populates="campaign")
    status: CampaignStatus = Field(default=CampaignStatus.DRAFT)
    locked_budget: Decimal = Field(default=0, max_digits=12, decimal_places=2)
    completed_at: datetime | None = Field(default=None, index=True)
    pause_requested_at: datetime | None = Field(default=None, index=True)
    paused_at: datetime | None = Field(default=None)

class CampaignCreate(CampaignBase):
    requester_id: uuid.UUID | None = None

class CampaignRead(CampaignBase):
    id: uuid.UUID
    status: CampaignStatus
    locked_budget: Decimal
    max_auto_accept_delay_hours: int = settings.MAX_AUTO_ACCEPT_DELAY_HOURS
    pause_requested_at: datetime | None = None
    paused_at: datetime | None = None
    pause_pending_assignments: int = 0
    pause_estimated_at: datetime | None = None
    ending_pending_assignments: int = 0


class WorkerCampaignView(SQLModel):
    campaign_id: uuid.UUID
    title: str
    description: str
    creator_username: str
    creator_rejection_rate: float | None
    stats: CampaignStats


class CampaignUpdate(SQLModel):
    title: str | None = None
    description: str | None = None
    auto_accept_delay_hours: int | None = Field(
        default=None,
        ge=0,
        le=settings.MAX_AUTO_ACCEPT_DELAY_HOURS,
    )


class CampaignAcceptancePolicyConfig(SQLModel):
    default_auto_accept_delay_hours: int = settings.AUTO_ACCEPT_DELAY_HOURS
    max_auto_accept_delay_hours: int = settings.MAX_AUTO_ACCEPT_DELAY_HOURS
    
