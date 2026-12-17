from datetime import datetime, timedelta, timezone
from uuid import UUID

import redis.asyncio as redis
from fastapi import BackgroundTasks
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.exceptions import (
    InvalidTokenException,
    UserNotFoundException,
    WrongTokenTypeException,
)
from src.app.core.logger import get_logger
from src.app.deps.dbs import db_session
from src.app.modules.auth.models.Tokens import TokenTypes
from src.app.modules.auth.models.Users import (
    User,
)
from src.app.modules.auth.services.email_service import (
    send_password_reset_email,
)
from src.app.modules.auth.utils.auth_utils import get_password_hash
from src.app.modules.auth.utils.jwt import create_token, decode_token
from src.app.modules.auth.utils.users_utils import (
    get_plaintext_email,
    get_user_by_email,
    get_user_by_id,
)

from src.app.modules.auth.services.user_service_common import _revoke_user_access

logger = get_logger(__name__)


async def _user_from_token(
    session: AsyncSession, token: str, expected_type: TokenTypes
) -> tuple[User, str]:
    try:
        payload = decode_token(token)
    except Exception as e:
        logger.warning("token_decode_failed", error=str(e))
        raise InvalidTokenException()

    if payload.get("typ") != expected_type:
        logger.warning("wrong_token_type_presented", typ=payload.get("typ"))
        raise WrongTokenTypeException()

    jti = payload.get("jti")
    if not jti:
        logger.warning("token_missing_jti")
        raise InvalidTokenException()

    user_id = payload.get("id")
    if not user_id:
        logger.warning("token_missing_user_id")
        raise InvalidTokenException()
    user = await get_user_by_id(session, UUID(user_id))
    if not user:
        logger.warning("user_not_found")
        raise UserNotFoundException()
    return user, jti


async def change_account_status(session: db_session, activate_token: str):
    user, _ = await _user_from_token(session, activate_token, TokenTypes.ACTIVATE)
    if user.deletion_requested_at is not None or user.is_anonymized:
        raise InvalidTokenException()

    user.is_activated = True
    session.add(user)
    await session.commit()
    await session.refresh(user)
    user.email = get_plaintext_email(user)

    logger.info("account_activated", user_id=str(user.id))

    return user


async def send_change_password_mail(
    session: db_session,
    redis_client: redis.Redis,
    email: str,
    background_tasks: BackgroundTasks,
):

    user = await get_user_by_email(session, email)

    if not user or user.is_blocked or user.is_anonymized:
        logger.info("password_change_requested_for_unknown_email", email=email)
        return {
            "message": "If an account with that email exists, a password reset link has been sent."
        }

    token = create_token(
        user.id,
        user.username,
        TokenTypes.CHANGE_PASSWORD,
        timedelta(minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES),
    )
    token_payload = decode_token(token)
    reset_token_ttl = int(token_payload["exp"]) - int(
        datetime.now(timezone.utc).timestamp()
    )
    if reset_token_ttl <= 0:
        raise InvalidTokenException()
    await redis_client.set(
        f"password_reset:{token_payload['jti']}",
        str(user.id),
        ex=reset_token_ttl,
    )
    background_tasks.add_task(
        send_password_reset_email,
        get_plaintext_email(user),
        token,
    )

    logger.info("password_change_mail_sent", user_id=str(user.id))

    return {"message": "success"}


async def change_password(
    session: db_session,
    redis_client: redis.Redis,
    password_change_token: str,
    plain_password: str,
):

    user, jti = await _user_from_token(
        session, password_change_token, TokenTypes.CHANGE_PASSWORD
    )
    if user.is_blocked or user.deletion_requested_at is not None:
        raise InvalidTokenException()

    active_user_id = await redis_client.getdel(f"password_reset:{jti}")
    if isinstance(active_user_id, bytes):
        active_user_id = active_user_id.decode("utf-8")
    if active_user_id != str(user.id):
        raise InvalidTokenException()

    hashed = get_password_hash(plain_password)
    user.hashed_password = hashed

    session.add(user)
    await session.commit()
    await session.refresh(user)
    await _revoke_user_access(session, redis_client, user)

    logger.info("password_changed", user_id=str(user.id))

    return user
