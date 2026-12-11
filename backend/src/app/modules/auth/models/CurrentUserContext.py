from uuid import UUID
from typing import Literal

from sqlmodel import Field, SQLModel

from src.app.modules.auth.models.Users import Role


class CurrentUserContext(SQLModel):
    session_id: str
    auth_method: Literal["session", "api_key"] = Field(default="session", exclude=True)

    user_id: UUID
    username: str
    roles: list[Role] = [Role.WORKER]
    is_superuser: bool = False
    is_totp_enabled: bool = False

    avatar_url: str | None = None
