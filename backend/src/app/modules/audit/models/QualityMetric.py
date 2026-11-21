import uuid
from typing import TYPE_CHECKING

from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from ...auth.models.Users import User


class QualityMetricBase(SQLModel):
    rejection_rate: float = Field(default=0.0)

    rejected_tasks: int = Field(default=0)
    total_tasks: int = Field(default=0)

    blocked: bool = Field(default=False)


class QualityMetric(QualityMetricBase, table=True):
    user_id: uuid.UUID = Field(foreign_key="user.id", primary_key=True)
    user: "User" = Relationship(back_populates="quality_metric")


class QualityMetricCreate(QualityMetricBase):
    user_id: uuid.UUID


class QualityMetricRead(QualityMetricBase):
    user_id: uuid.UUID

# Do usunięcia ?
class QualityMetricUpdate(SQLModel):
    rejection_rate: float | None = None

    rejected_tasks: int | None = None
    total_tasks: int | None = None