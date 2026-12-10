import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timezone
from uuid import UUID

import redis.asyncio as redis
from fastapi import Request, Response
from pydantic import ValidationError
from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.modules.auth.models.SessionData import SessionData, StoredSession
from src.app.modules.auth.models.Users import User

logger = get_logger(__name__)

SESSION_ID_BYTES = 16
SESSION_VERIFIER_BYTES = 32
CSRF_TOKEN_BYTES = 32
SESSION_ID_LENGTH = (SESSION_ID_BYTES * 8 + 5) // 6
SESSION_VERIFIER_LENGTH = (SESSION_VERIFIER_BYTES * 8 + 5) // 6
SESSION_COOKIE_PATTERN = re.compile(
    rf"[A-Za-z0-9_-]{{{SESSION_ID_LENGTH}}}\.[A-Za-z0-9_-]{{{SESSION_VERIFIER_LENGTH}}}"
)


def _hash_verifier(verifier: str) -> str:
    return hashlib.sha256(verifier.encode("ascii")).hexdigest()


def _redis_text(value: str | bytes) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else value


def _parse_session_cookie(cookie_value: str) -> tuple[str, str] | None:
    if not SESSION_COOKIE_PATTERN.fullmatch(cookie_value):
        return None
    session_id, verifier = cookie_value.split(".", 1)
    return session_id, verifier


async def getSessionDataFromCookie(
    redis: redis.Redis,
    cookie_value: str,
) -> SessionData | None:
    parsed_cookie = _parse_session_cookie(cookie_value)
    if parsed_cookie is None:
        return None

    session_id, verifier = parsed_cookie
    session_raw = await redis.get(f"session:{session_id}")
    if not session_raw:
        return None

    stored_session = StoredSession(**json.loads(session_raw))
    if not hmac.compare_digest(
        stored_session.verifier_hash,
        _hash_verifier(verifier),
    ):
        return None

    return SessionData(**stored_session.model_dump(exclude={"verifier_hash"}))


async def getCsrfToken(
    redis: redis.Redis,
    cookie_value: str | None,
) -> str | None:
    if not cookie_value:
        return None

    session_data = await getSessionDataFromCookie(redis, cookie_value)
    if session_data is None:
        return None

    csrf_key = f"session_csrf:{session_data.session_id}"
    existing_token = await redis.get(csrf_key)
    if existing_token:
        return _redis_text(existing_token)

    session_key = f"session:{session_data.session_id}"
    session_ttl = await redis.ttl(session_key)
    if session_ttl == -2 or session_ttl == 0:
        return None

    csrf_token = secrets.token_urlsafe(CSRF_TOKEN_BYTES)
    created = await redis.set(
        name=csrf_key,
        value=csrf_token,
        ex=session_ttl if session_ttl > 0 else None,
        nx=True,
    )
    if created:
        return csrf_token

    existing_token = await redis.get(csrf_key)
    return _redis_text(existing_token) if existing_token else None


async def verifyCsrfToken(
    redis: redis.Redis,
    session_id: str,
    csrf_token: str | None,
) -> bool:
    if not csrf_token:
        return False

    expected_token = await redis.get(f"session_csrf:{session_id}")
    if not expected_token:
        return False

    try:
        expected_bytes = _redis_text(expected_token).encode("ascii")
        csrf_bytes = csrf_token.encode("ascii")
    except UnicodeEncodeError:
        return False
    return hmac.compare_digest(expected_bytes, csrf_bytes)


async def createSession(
    request: Request,
    response: Response,
    user: User,
    redis: redis.Redis,
    remember_me: bool = False,
) -> None:

    generated_session_id = secrets.token_urlsafe(SESSION_ID_BYTES)
    verifier = secrets.token_urlsafe(SESSION_VERIFIER_BYTES)
    cookie_value = f"{generated_session_id}.{verifier}"

    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
    else:
        ip = request.client.host if request.client else None
    device = request.headers.get("user-agent", "unknown")

    user_session = StoredSession(
        session_id=generated_session_id,
        created_at=datetime.now(timezone.utc).isoformat(),
        device=device,
        ip=ip,

        user_id=user.id,
        username=user.username,
        roles=user.roles,
        is_superuser=user.is_superuser,
        is_totp_enabled=user.is_totp_enabled,
        is_blocked=user.is_blocked,
        remember_me=remember_me,

        avatar_url="/api/users/me/avatar" if user.avatar_url else None,
        verifier_hash=_hash_verifier(verifier),
    )

    redis_key = f"session:{generated_session_id}"
    redis_user_key = f"user_session:{user.id}"
    session_ttl = settings.SESSION_REMEMBER_TTL if remember_me else settings.SESSION_TTL

    await redis.set(
        name=redis_key,
        value=user_session.model_dump_json(),
        ex=session_ttl
    )
    await redis.set(
        name=f"session_csrf:{generated_session_id}",
        value=secrets.token_urlsafe(CSRF_TOKEN_BYTES),
        ex=session_ttl,
    )

    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=cookie_value,
        max_age=session_ttl,
        httponly=settings.SESSION_HTTP_ONLY,
        secure=settings.SESSION_SECURE,
        samesite=settings.SESSION_SAME_SITE
    )

    await redis.sadd(
        redis_user_key,
        generated_session_id
    )

    logger.info("created_session_for_user", user_id=str(user.id), device=device, ip=ip, uuid=str(user.id))

async def getSessionsByUserId(
    redis: redis.Redis,
    user_id: UUID
) -> list[str]:
    session_ids = await redis.smembers(f"user_session:{user_id}")
    
    active_sessions = []
    
    for session_id in list(session_ids):
        session_raw = await redis.get(f"session:{session_id}")
        if not session_raw:
            await redis.srem(f"user_session:{user_id}", session_id)
            continue

        try:
            StoredSession.model_validate_json(session_raw)
        except ValidationError:
            await deleteSession(redis, session_id)
            continue

        active_sessions.append(session_id)
            
    return active_sessions


async def getSessionDataByUserId(
    redis: redis.Redis,
    user_id: UUID
) -> list[SessionData]:
    session_ids = await getSessionsByUserId(redis, user_id)
    session_data_list = []
    for session_id in session_ids:
        session_data_raw = await redis.get(f"session:{session_id}")
        if session_data_raw:
            session_data = SessionData(**json.loads(session_data_raw))
            session_data_list.append(session_data)
    return session_data_list

async def updateSession(
    redis: redis.Redis,
    session_id: str,
    updated_data: dict
) -> None:
    
    session_data_raw = await redis.get(f"session:{session_id}")
    
    if session_data_raw:
        session_data = StoredSession(**json.loads(session_data_raw))
        for key, value in updated_data.items():
            setattr(session_data, key, value)
        session_ttl = settings.SESSION_REMEMBER_TTL if session_data.remember_me else settings.SESSION_TTL
        await redis.set(f"session:{session_id}", session_data.model_dump_json(), ex=session_ttl)


async def deleteSession(
    redis: redis.Redis,
    session_id: str
) -> None:
    session_raw = await redis.get(f"session:{session_id}")
    if session_raw:
        session_data = SessionData(**json.loads(session_raw))
        await redis.srem(f"user_session:{session_data.user_id}", session_id)
    await redis.delete(f"session:{session_id}", f"session_csrf:{session_id}")

