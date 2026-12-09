from uuid import UUID

from pydantic import BaseModel

from src.app.modules.auth.models.Users import Role


class SessionData(BaseModel):
    session_id: str
    created_at: str
    device: str
    ip: str | None

    user_id: UUID
    username: str
    roles: list[Role] = [Role.WORKER]
    is_superuser: bool = False
    is_totp_enabled: bool = False
    is_blocked: bool = False
    remember_me: bool = False
    # is_banned: bool = False

    avatar_url: str | None = None


class StoredSession(SessionData):
    verifier_hash: str
