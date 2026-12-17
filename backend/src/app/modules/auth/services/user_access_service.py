from uuid import UUID

import redis.asyncio as redis
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    ForbiddenException,
    UserNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.Users import (
    Role,
    User,
    UserAccessUpdate,
    UserRead,
)
from src.app.modules.auth.services.session_service import (
    deleteSession,
    getSessionsByUserId,
    updateSession,
)
from src.app.modules.auth.utils.api_keys import api_key_cache_payload
from src.app.modules.auth.utils.users_utils import (
    get_user_by_id,
)

from src.app.modules.auth.services.user_service_common import (
    _user_read_with_plaintext_email,
)

logger = get_logger(__name__)


async def change_user_role(
    redis: redis.Redis,
    session: AsyncSession,
    user_id: UUID,
    is_superuser: bool,
):
    if user_id == SYSTEM_USER_ID:
        raise ForbiddenException("The system account cannot be modified")
    user = await get_user_by_id(session, user_id)
    if not user:
        logger.warning("user_change_role_failed_not_found", user_id=user_id)
        raise UserNotFoundException()

    user.is_superuser = is_superuser
    session.add(user)
    await session.commit()
    await session.refresh(user)

    if user.id is None:
        logger.warning("user_change_role_failed_not_found", user_id=user_id)
        raise UserNotFoundException()

    session_ids = await getSessionsByUserId(redis, user.id)
    for id in session_ids:
        await updateSession(redis, id, {"is_superuser": user.is_superuser})

    logger.info(
        "user_superuser_status_changed_succesfully",
        user_id=user.id,
        is_superuser=is_superuser,
    )

    return {
        "message": "User superuser status changed successfully",
        "is_superuser": is_superuser,
    }


async def update_user_access(
    redis: redis.Redis,
    session: AsyncSession,
    user_id: UUID,
    access_update: UserAccessUpdate,
) -> UserRead:
    if user_id == SYSTEM_USER_ID:
        raise ForbiddenException("The system account cannot be modified")
    user = await get_user_by_id(session, user_id)
    if not user:
        raise UserNotFoundException()

    roles = [role if isinstance(role, Role) else Role(role) for role in user.roles]
    user.roles = roles
    roles_to_add = [access_update.role]
    if access_update.role == Role.REQUESTER:
        roles_to_add.append(Role.AUDITOR)

    roles_to_add = [role for role in roles_to_add if role not in roles]
    if not roles_to_add:
        return _user_read_with_plaintext_email(user)

    user.roles = [*roles, *roles_to_add]

    session.add(user)
    await session.commit()
    await session.refresh(user)
    user.roles = [role if isinstance(role, Role) else Role(role) for role in user.roles]

    for session_id in await getSessionsByUserId(redis, user.id):
        await updateSession(
            redis,
            session_id,
            {"roles": user.roles},
        )
    return _user_read_with_plaintext_email(user)


async def _sync_blocked_user_access(
    session: AsyncSession,
    redis_client: redis.Redis,
    user: User,
    blocked: bool,
) -> None:
    if blocked:
        for session_id in await getSessionsByUserId(redis_client, user.id):
            await deleteSession(redis_client, session_id)

    result = await session.exec(select(APIKey).where(APIKey.user_id == user.id))
    for api_key in result.all():
        cache_key = f"apikey:{api_key.hashed_key}"
        if blocked:
            await redis_client.delete(cache_key)
        else:
            await redis_client.set(
                cache_key,
                api_key_cache_payload(user, api_key),
            )


async def block_user(
    session: AsyncSession,
    user_id: UUID,
    redis_client: redis.Redis | None = None,
):
    user = await get_user_by_id(session, user_id)
    if not user:
        logger.warning("user_block_failed_not_found", user_id=user_id)
        raise UserNotFoundException()

    user.is_blocked = True
    session.add(user)

    result = await session.exec(
        select(QualityMetric).where(QualityMetric.user_id == user_id)
    )
    metric = result.one_or_none()
    if metric is not None:
        metric.blocked = True
        session.add(metric)

    await session.commit()
    await session.refresh(user)

    if redis_client is not None:
        await _sync_blocked_user_access(session, redis_client, user, blocked=True)

    logger.info("user_blocked_succesfully", user_id=user.id)

    return {"message": "User blocked successfully", "is_blocked": True}


async def set_user_blocked(
    session: AsyncSession,
    redis_client: redis.Redis,
    user_id: UUID,
    is_blocked: bool,
) -> UserRead:
    if user_id == SYSTEM_USER_ID:
        raise ForbiddenException("The system account cannot be modified")
    if is_blocked:
        await block_user(session, user_id, redis_client)
    else:
        user = await get_user_by_id(session, user_id)
        if not user:
            logger.warning("user_unblock_failed_not_found", user_id=user_id)
            raise UserNotFoundException()
        if user.deletion_requested_at is not None or user.is_anonymized:
            raise ForbiddenException("An account pending deletion cannot be unblocked")

        user.is_blocked = False
        metric_result = await session.exec(
            select(QualityMetric).where(QualityMetric.user_id == user_id)
        )
        metric = metric_result.one_or_none()
        if metric is not None:
            metric.blocked = False
            session.add(metric)
        session.add(user)
        await session.commit()
        await session.refresh(user)
        await _sync_blocked_user_access(session, redis_client, user, blocked=False)
        logger.info("user_unblocked_successfully", user_id=str(user_id))

    user = await get_user_by_id(session, user_id)
    if not user:
        raise UserNotFoundException()
    return _user_read_with_plaintext_email(user)
