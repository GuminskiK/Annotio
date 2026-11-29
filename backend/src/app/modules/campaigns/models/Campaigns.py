import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING

from sqlmodel import Field, Relationship, SQLModel
from src.app.modules.tasks.models.Stats import CampaignStats

if TYPE_CHECKING:
    from ...auth.models.Users import User
    from ...tasks.models.Tasks import Task

class AcceptanceStrategy(Enum):
    AUTO_ACCEPT = "auto_accept"
    AUDITOR_REQUIRED = "auditor_required"

class CampaignStatus(Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    FINISHED = "finished"

class CampaignBase(SQLModel):
    client_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    title: str
    description: str
    acceptance_strategy: AcceptanceStrategy
    

class Campaign(CampaignBase, table = True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    client: "User" = Relationship(back_populates="campaigns")
    tasks: list["Task"] = Relationship(back_populates="campaign")
    status: CampaignStatus = Field(default=CampaignStatus.DRAFT)
    locked_budget: Decimal = Field(default=0, max_digits=12, decimal_places=2)
    completed_at: datetime | None = Field(default=None, index=True)

class CampaignCreate(CampaignBase):
    client_id: uuid.UUID | None = None

class CampaignRead(CampaignBase):
    id: uuid.UUID
    status: CampaignStatus
    locked_budget: Decimal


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
    acceptance_strategy: AcceptanceStrategy | None = None
    
