import secrets
import string

import pyotp
import redis.asyncio as redis
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.exceptions import (
    Invalid2FACodeException,
    TwoFaAlreadyEnabledException,
    TwoFaNotEnabledException,
    TwoFaNotInitiatedException,
    TwoFaSecretMissingException,
    UserNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.deps.users import CurrentUserContext
from src.app.modules.auth.models.BackupCodes import BackupCode
from src.app.modules.auth.utils.users_utils import get_user_by_id
from src.app.modules.auth.utils.auth_utils import get_password_hash, verify_password
from src.app.modules.auth.utils.totp_crypto import decrypt_totp_secret, encrypt_totp_secret
from src.app.modules.auth.services.session_service import getSessionsByUserId, updateSession

logger = get_logger(__name__)


async def generate_setup_data(user_context: CurrentUserContext, session: AsyncSession):
    
    user = await get_user_by_id(session, user_context.user_id)
    
    if not user:
        logger.error("user_not_found", user_id=str(user_context.user_id))
        raise UserNotFoundException()

    if user.is_totp_enabled:
        logger.info("2fa_setup_already_enabled", user_id=str(user.id))
        raise TwoFaAlreadyEnabledException()

    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    provisioning_uri = totp.provisioning_uri(
        name=user.username, issuer_name=settings.APP_NAME
    )

    user.totp_secret = encrypt_totp_secret(secret, user.id)
    session.add(user)
    await session.commit()
    await session.refresh(user)

    return {
            "secret": secret,
            "qr_code_uri": provisioning_uri
        }


async def verify_and_enable(user_context: CurrentUserContext, redis: redis.Redis, session: AsyncSession, code: str):

    user = await get_user_by_id(session, user_context.user_id)

    if not user:
        logger.error("user_not_found", user_id=str(user_context.user_id))
        raise UserNotFoundException()

    if user.is_totp_enabled:
        raise TwoFaAlreadyEnabledException()

    if not user.totp_secret:
        raise TwoFaNotInitiatedException()

    totp = pyotp.TOTP(decrypt_totp_secret(user.totp_secret, user.id))
    if not totp.verify(code):
        raise Invalid2FACodeException()

    for old_backup_code in user.backup_codes:
        await session.delete(old_backup_code)

    codes = []

    for i in range(10):
        code = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(8))
        codes.append(code)
        hashed = get_password_hash(code)
        user.backup_codes.append(BackupCode(user_id=user.id, code_hash=hashed))

    user.is_totp_enabled = True
    session.add(user)
    await session.commit()

    session_ids = await getSessionsByUserId(redis, user_context.user_id)
    for id in session_ids:
        await updateSession(redis, id, {"is_totp_enabled": True})

    logger.info("2fa_enabled", user_id=str(user.id))

    return {
        "message": "2FA successfully enabled",
        "backup_codes": codes,
    }


async def verify_and_disable(user_context: CurrentUserContext, redis: redis.Redis, session: AsyncSession, code: str):

    user = await get_user_by_id(session, user_context.user_id)

    if not user:
        logger.error("user_not_found", user_id=str(user_context.user_id))
        raise UserNotFoundException()

    if not user.is_totp_enabled:
        raise TwoFaNotEnabledException()

    if not user.totp_secret:
        raise TwoFaSecretMissingException()

    totp = pyotp.TOTP(decrypt_totp_secret(user.totp_secret, user.id))
    normalized_code = code.strip().upper()
    valid_code = totp.verify(normalized_code)
    if not valid_code:
        for backup_code in user.backup_codes:
            if verify_password(normalized_code, backup_code.code_hash):
                valid_code = True
                break

    if not valid_code:
        raise Invalid2FACodeException()

    for backup_code in list(user.backup_codes):
        await session.delete(backup_code)

    user.is_totp_enabled = False
    user.totp_secret = None
    session.add(user)
    await session.commit()

    session_ids = await getSessionsByUserId(redis, user_context.user_id)
    for id in session_ids:
        await updateSession(redis, id, {"is_totp_enabled": False})

    logger.info("2fa_disabled", user_id=str(user.id))

    return {"message": "2FA successfully disabled"}
