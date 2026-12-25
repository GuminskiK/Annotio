import asyncio
import json
import secrets
from uuid import UUID

import pyotp
import redis.asyncio as redis
from fastapi import Request, Response, status
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.exceptions import (
    Invalid2FACodeException,
    InvalidCredentialsException,
    Required2FACodeException,
    TwoFaSecretMissingException,
    UserNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.modules.auth.services.session_service import (
    createSession,
    deleteSession,
    getSessionDataFromCookie,
)
from src.app.modules.auth.utils.auth_utils import verify_password
from src.app.modules.auth.utils.totp_crypto import decrypt_totp_secret
from src.app.modules.auth.utils.users_utils import get_user_by_id, get_user_by_username

logger = get_logger(__name__)

async def login(
    request: Request,
    response: Response,
    redis: redis.Redis,
    session: AsyncSession,
    username: str | None,
    password: str | None,
    remember_me: bool = False,
) -> dict:

    await asyncio.sleep(settings.LOGIN_DELAY_SECONDS)

    if not username or not password:
        logger.warning("missing_credentials_attempt")
        raise InvalidCredentialsException()

    user = await get_user_by_username(session, username)
    if not user:
        verify_password(password, settings.DUMMY_HASH)
        logger.warning("invalid_user_login_attempt", username=username)
        raise InvalidCredentialsException()

    if not verify_password(password, user.hashed_password):
        logger.warning("invalid_credentials_attempt", username=username)
        raise InvalidCredentialsException()

    if user.is_blocked:
        logger.warning("blocked_user_login_attempt", user_id=str(user.id))
        raise InvalidCredentialsException(detail="Account is blocked")

    if not user.is_activated:
        logger.warning("inactive_user_login_attempt", username=username)
        raise InvalidCredentialsException(detail="Please activate your account")

    if user.is_totp_enabled:

        mfa_token = secrets.token_urlsafe(32)

        await redis.setex(
            f"mfa_pending:{mfa_token}",
            settings.MFA_PENDING_TTL_SECONDS,
            json.dumps({"user_id": str(user.id), "remember_me": remember_me}),
        )

        logger.info("2fa_required_for_login", user_id=str(user.id))

        response.status_code = status.HTTP_202_ACCEPTED

        return {
            "status": "mfa_required", 
            "mfa_token": mfa_token,
            "message": "Podaj kod 2FA"
        }

    await createSession(request, response, user, redis, remember_me=remember_me)

    logger.info("user_logged_in", user_id=str(user.id), uuid=str(user.id))

    return {"message": "Logged in successfully!"}


async def login_mfa(
    request: Request,
    response: Response,
    redis: redis.Redis,
    session: AsyncSession,
    mfa_token: str,
    mfa_code: str,     
    remember_me: bool = False,
):
    user_id = await redis.get(f"mfa_pending:{mfa_token}")
    if not user_id:
        raise InvalidCredentialsException(detail="Sesja 2FA wygasła lub jest nieprawidłowa")

    user_id_str = user_id.decode("utf-8") if isinstance(user_id, bytes) else user_id
    try:
        pending_data = json.loads(user_id_str)
        user_id_str = pending_data["user_id"]
        remember_me = bool(pending_data.get("remember_me", False))
    except (json.JSONDecodeError, TypeError, KeyError):
        pass

    user = await get_user_by_id(session, UUID(user_id_str))

    if not user:
        logger.warning("user_not_found", user_id = user_id)
        raise UserNotFoundException()

    if user.is_blocked:
        logger.warning("blocked_user_mfa_login_attempt", user_id=str(user.id))
        raise InvalidCredentialsException(detail="Account is blocked")

    if not mfa_code:
        logger.info("2fa_code_missing", username=user.username)
        raise Required2FACodeException()

    if user.totp_secret is None:
        logger.warning("2fa_secret_missing", username=user.username)
        raise TwoFaSecretMissingException()
    
    totp = pyotp.TOTP(decrypt_totp_secret(user.totp_secret, user.id))
    if not totp.verify(mfa_code):

        if len(mfa_code) == 6:
            logger.warning("invalid_2fa_code_attempt", username=user.username)
            raise Invalid2FACodeException()
        
        elif len(mfa_code) == 8:
            for backup_code in user.backup_codes:
                if verify_password(mfa_code, backup_code.code_hash):
                    await session.delete(backup_code)
                    await session.commit()
                    await createSession(request, response, user, redis, remember_me=remember_me)
                    logger.info("user_logged_in_with_backup_code", user_id=str(user.id), uuid=str(user.id))
                    return {"message": "Logged in successfully!"}

        raise Invalid2FACodeException()

    await createSession(request, response, user, redis, remember_me=remember_me)

    logger.info("user_logged_in", user_id=str(user.id), uuid=str(user.id))

    return {"message": "Logged in successfully!"}

    
async def logout(request: Request, response: Response, redis: redis.Redis):
    session_cookie = request.cookies.get(settings.SESSION_COOKIE_NAME)
    session_data = (
        await getSessionDataFromCookie(redis, session_cookie)
        if session_cookie
        else None
    )
    if session_data:
        await deleteSession(redis, session_data.session_id)
    response.delete_cookie(settings.SESSION_COOKIE_NAME)

    logger.info(
        "user_logged_out",
        session_id=session_data.session_id if session_data else None,
    )

    return {"message": "Logged out successfully!"}
