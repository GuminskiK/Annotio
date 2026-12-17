from datetime import timedelta
from uuid import UUID

import redis.asyncio as redis
from fastapi import BackgroundTasks, File, UploadFile
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.exceptions import (
    EmailTakenException,
    ForbiddenException,
    NoFileException,
    NoFileNameException,
    NoFileTypeException,
    UsernameTakenException,
    UserNotFoundException,
    WrongFileTypeException,
)
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.core.system_account import SYSTEM_EMAIL, SYSTEM_USER_ID, SYSTEM_USERNAME
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.auth.models.CurrentUserContext import CurrentUserContext
from src.app.modules.auth.models.Tokens import TokenTypes
from src.app.modules.auth.models.Users import (
    User,
    UserCreate,
    UserUpdate,
)
from src.app.modules.auth.services.email_service import (
    send_activation_email,
)
from src.app.modules.auth.services.session_service import (
    getSessionsByUserId,
    updateSession,
)
from src.app.modules.auth.utils.auth_utils import get_password_hash
from src.app.modules.auth.utils.email_crypto import encrypt_email
from src.app.modules.auth.utils.jwt import create_token
from src.app.modules.auth.utils.users_utils import (
    get_plaintext_email,
    get_blind_index,
    get_user_by_email,
    get_user_by_id,
    get_user_by_username,
)
from src.app.modules.finance.models.Wallet import Wallet

from src.app.modules.auth.services.user_service_common import (
    _revoke_user_access,
    _user_read_with_plaintext_email,
)
from src.app.modules.auth.services.user_access_service import (
    block_user as block_user,
    change_user_role as change_user_role,
    set_user_blocked as set_user_blocked,
    update_user_access as update_user_access,
)
from src.app.modules.auth.services.user_closure_service import (
    remove_user as remove_user,
)
from src.app.modules.auth.services.user_token_service import (
    change_account_status as change_account_status,
    change_password as change_password,
    send_change_password_mail as send_change_password_mail,
)

logger = get_logger(__name__)


async def create_user(
    session: AsyncSession, user: UserCreate, background_tasks: BackgroundTasks
):
    if user.username == SYSTEM_USERNAME or user.email.lower() == SYSTEM_EMAIL:
        raise ForbiddenException("The system account identity is reserved")
    if await get_user_by_username(session, user.username):
        logger.warning("user_create_failed_username_taken")
        raise UsernameTakenException()

    if await get_user_by_email(session, user.email):
        logger.warning("user_create_failed_email_taken")
        raise EmailTakenException()

    hashed = get_password_hash(user.plain_password)

    user_data = user.model_dump(exclude={"plain_password", "email"})
    email_blind_index = get_blind_index(user.email)

    db_user = User(
        **user_data,
        email=encrypt_email(user.email),
        hashed_password=hashed,
        email_blind_index=email_blind_index,
    )

    db_user.wallet = Wallet(user_id=db_user.id)
    db_user.quality_metric = QualityMetric(user_id=db_user.id)

    session.add(db_user)
    await session.commit()
    await session.refresh(db_user)

    logger.info("user_created_succesfully", user_id=db_user.id)

    if not db_user.id:
        logger.warning("user_create_failed_no_id")
        raise UserNotFoundException()
    token = create_token(
        db_user.id,
        db_user.username,
        TokenTypes.ACTIVATE,
        timedelta(days=settings.ACTIVATE_TOKEN_EXPIRE_DAYS),
    )

    background_tasks.add_task(send_activation_email, user.email, token)
    return _user_read_with_plaintext_email(db_user)


async def fetch_user_by_id(session: AsyncSession, user_id: UUID) -> User:

    user = await get_user_by_id(session, user_id)
    if not user:
        logger.warning("user_fetch_failed_not_found", user_id=user_id)
        raise UserNotFoundException()
    user.email = get_plaintext_email(user)
    return user


async def fetch_all_users(session: AsyncSession) -> list[User]:
    result = await session.exec(select(User))
    users = list(result.all())
    for user in users:
        user.email = get_plaintext_email(user)
    return users


async def update_user(
    redis: redis.Redis, session: AsyncSession, user_update: UserUpdate, user_id: UUID
) -> User:
    if user_id == SYSTEM_USER_ID:
        raise ForbiddenException("The system account cannot be modified")
    if user_update.username == SYSTEM_USERNAME or (
        user_update.email and user_update.email.lower() == SYSTEM_EMAIL
    ):
        raise ForbiddenException("The system account identity is reserved")

    user = await get_user_by_id(session, user_id)
    if not user:
        logger.warning("user_update_failed_not_found", user_id=user_id)
        raise UserNotFoundException()

    if user_update.plain_password:
        hashed = get_password_hash(user_update.plain_password)
        user.hashed_password = hashed

    if user_update.email:
        existing_user = await get_user_by_email(session, user_update.email)

        if existing_user and existing_user.id != user_id:
            logger.warning(
                "user_patch_failed_email_taken",
                user_id=user_id,
            )
            raise EmailTakenException()

        user.email = encrypt_email(user_update.email)
        user.email_blind_index = get_blind_index(user_update.email)

    update_data = user_update.model_dump(
        exclude_unset=True,
        exclude={"plain_password", "email"},
    )
    for key, value in update_data.items():
        setattr(user, key, value)

    session.add(user)
    await session.commit()
    await session.refresh(user)

    session_ids = await getSessionsByUserId(redis, user.id)
    if not user_update.plain_password:
        for id in session_ids:
            await updateSession(redis, id, {"username": user.username})
    else:
        await _revoke_user_access(session, redis, user)

    logger.info("user_updated_succesfully", user_id=user.id)
    user.email = get_plaintext_email(user)
    return user


async def upload_avatar(
    redis: redis.Redis,
    session: AsyncSession,
    user: CurrentUserContext,
    file: UploadFile = File(...),
):

    if file is None:
        raise NoFileException()

    if file.content_type is None:
        raise NoFileTypeException()

    if file.filename is None:
        raise NoFileNameException()

    if not file.content_type.startswith("image/"):
        raise WrongFileTypeException()

    object_name = await object_storage.upload(
        await file.read(), file.filename, file.content_type, prefix="avatars"
    )
    avatar_object_name = object_name

    current_user = await get_user_by_id(session, user.user_id)
    if not current_user:
        logger.warning("user_avatar_upload_failed_not_found", user_id=user.user_id)
        raise UserNotFoundException()

    current_user.avatar_url = avatar_object_name
    session.add(current_user)
    await session.commit()
    await session.refresh(current_user)

    if current_user.id is None:
        logger.warning("user_avatar_upload_failed_not_found", user_id=user.user_id)
        raise UserNotFoundException()

    session_ids = await getSessionsByUserId(redis, current_user.id)
    for id in session_ids:
        await updateSession(redis, id, {"avatar_url": "/api/users/me/avatar"})

    logger.info("user_avatar_uploaded_succesfully", user_id=user.user_id)
    return {"avatar_url": "/api/users/me/avatar"}
