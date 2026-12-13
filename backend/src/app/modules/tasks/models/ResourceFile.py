import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from .Tasks import Task

class ResourceFileBase(SQLModel):
    task_id: uuid.UUID = Field(foreign_key="task.id", index=True)
    storage_path: str
    original_name: str
    content_type: str | None = Field(default=None, max_length=255)
    size_bytes: int | None = Field(
        default=None,
        ge=0,
        nullable=True,
        sa_type=BigInteger,
    )
    retention_period: datetime | None = None


class ResourceFile(ResourceFileBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    task: "Task" = Relationship(back_populates="resource_files")

class ResourceFileCreate(ResourceFileBase):
    pass


class ResourceFileRead(ResourceFileBase):
    id: uuid.UUID


class TaskResourceRead(SQLModel):
    id: uuid.UUID
    original_name: str
    content_type: str | None
    size_bytes: int | None
