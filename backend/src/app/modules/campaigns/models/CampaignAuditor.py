import uuid

from sqlmodel import Field, SQLModel, UniqueConstraint


class CampaignAuditor(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint("campaign_id", "auditor_id", name="uq_campaign_auditor"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    campaign_id: uuid.UUID = Field(foreign_key="campaign.id", index=True)
    auditor_id: uuid.UUID = Field(foreign_key="user.id", index=True)


class CampaignAuditorInvite(SQLModel):
    username: str = Field(min_length=3, max_length=40)


class CampaignAuditorRead(SQLModel):
    auditor_id: uuid.UUID
    username: str
