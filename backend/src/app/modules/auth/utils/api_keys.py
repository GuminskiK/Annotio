import hashlib
import json

from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.Users import User


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()


def api_key_cache_payload(user: User, api_key: APIKey) -> str:
    return json.dumps({
        "id": str(user.id),
        "session_id": f"api-key:{api_key.id}",
        "username": user.username,
        "roles": [getattr(role, "value", role) for role in user.roles],
        "is_superuser": user.is_superuser,
        "is_totp_enabled": user.is_totp_enabled,
        "avatar_url": "/api/users/me/avatar" if user.avatar_url else None,
        "is_blocked": user.is_blocked,
    })
