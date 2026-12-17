import json
from datetime import datetime, timedelta, timezone
from uuid import UUID

import redis.asyncio as redis
from fastapi import BackgroundTasks, File, UploadFile
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.exceptions import (
    EmailTakenException,
    ForbiddenException,
    InvalidTokenException,
    NoFileException,
    NoFileNameException,
    NoFileTypeException,
    UsernameTakenException,
    UserNotFoundException,
    WrongFileTypeException,
    WrongTokenTypeException,
)
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.core.system_account import SYSTEM_EMAIL, SYSTEM_USER_ID, SYSTEM_USERNAME
from src.app.deps.dbs import db_session
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.CurrentUserContext import CurrentUserContext
from src.app.modules.auth.models.Tokens import TokenTypes
from src.app.modules.auth.models.Users import (
    Role,
    User,
    UserAccessUpdate,
    UserCreate,
    UserRead,
    UserUpdate,
)
from src.app.modules.auth.services.email_service import (
    send_activation_email,
    send_password_reset_email,
)
from src.app.modules.auth.services.session_service import (
    deleteSession,
    getSessionsByUserId,
    updateSession,
)
from src.app.modules.auth.utils.auth_utils import get_password_hash
from src.app.modules.auth.utils.email_crypto import encrypt_email
from src.app.modules.auth.utils.jwt import create_token, decode_token
from src.app.modules.auth.utils.users_utils import (
    get_plaintext_email,
    get_blind_index,
    get_user_by_email,
    get_user_by_id,
    get_user_by_username,
)
from src.app.modules.finance.models.Wallet import Wallet

logger = get_logger(__name__)


def _user_read_with_plaintext_email(user: User) -> UserRead:
    response = UserRead.model_validate(user)
    response.email = get_plaintext_email(user)
    return response


async def create_user(
        session: AsyncSession,
        user: UserCreate,
        background_tasks: BackgroundTasks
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
    token = create_token(db_user.id, db_user.username, TokenTypes.ACTIVATE, timedelta(days=settings.ACTIVATE_TOKEN_EXPIRE_DAYS))


    background_tasks.add_task(send_activation_email, user.email, token)
    return _user_read_with_plaintext_email(db_user)

async def fetch_user_by_id(
    session: AsyncSession, 
    user_id: UUID
) -> User:
    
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
    redis: redis.Redis,
    session: AsyncSession, 
    user_update: UserUpdate,
    user_id: UUID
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
            await updateSession( redis, id, {"username": user.username})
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

    logger.info("user_superuser_status_changed_succesfully", user_id=user.id, is_superuser=is_superuser)

    return {"message": "User superuser status changed successfully", "is_superuser": is_superuser}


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

    roles = [
        role if isinstance(role, Role) else Role(role)
        for role in user.roles
    ]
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
    user.roles = [
        role if isinstance(role, Role) else Role(role)
        for role in user.roles
    ]

    for session_id in await getSessionsByUserId(redis, user.id):
        await updateSession(
            redis,
            session_id,
            {"roles": user.roles},
        )
    return _user_read_with_plaintext_email(user)
    

async def _revoke_user_access(
    session: AsyncSession,
    redis_client: redis.Redis,
    user: User,
) -> None:
    for session_id in await getSessionsByUserId(redis_client, user.id):
        await deleteSession(redis_client, session_id)

    result = await session.exec(select(APIKey).where(APIKey.user_id == user.id))
    for api_key in result.all():
        await redis_client.delete(f"apikey:{api_key.hashed_key}")
        await session.delete(api_key)
    await session.commit()


async def remove_user(
    redis_client: redis.Redis,
    session: AsyncSession,
    user_id: UUID,
    is_admin: bool = False,
):
    if user_id == SYSTEM_USER_ID:
        raise ForbiddenException("The system account cannot be deleted")
    user_result = await session.exec(
        select(User).where(User.id == user_id).with_for_update()
    )
    user = user_result.one_or_none()
    if not user:
        logger.warning("user_remove_failed_not_found", user_id=user_id)
        raise UserNotFoundException()
    if user.is_superuser:
        raise ForbiddenException("Superuser accounts cannot be deleted")

    from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
    from src.app.modules.campaigns.services.campaign_service import (
        _campaign_open_assignment_budget,
        _release_campaign_budget_to,
    )
    from src.app.modules.finance.models.PaymentOperation import PaymentOperation, PaymentOperationStatus
    from src.app.modules.tasks.models.TaskAssignments import OPEN_ASSIGNMENT_STATUSES, TaskAssignment

    campaigns_result = await session.exec(
        select(Campaign).where(Campaign.requester_id == user_id).with_for_update()
    )
    campaigns = list(campaigns_result.all())
    if is_admin:
        wallet_result = await session.exec(
            select(Wallet).where(Wallet.user_id == user_id).with_for_update()
        )
        wallet = wallet_result.one_or_none()
        pending = await session.exec(
            select(PaymentOperation.id).where(
                PaymentOperation.user_id == user_id,
                PaymentOperation.status == PaymentOperationStatus.PENDING,
            ).limit(1)
        )
        open_assignment = await session.exec(
            select(TaskAssignment.id).where(
                TaskAssignment.worker_id == user_id,
                col(TaskAssignment.status).in_(OPEN_ASSIGNMENT_STATUSES),
            ).limit(1)
        )
        if (
            wallet is None
            or wallet.available_balance != 0
            or wallet.locked_balance != 0
            or pending.first() is not None
            or open_assignment.first() is not None
            or any(campaign.status != CampaignStatus.FINISHED for campaign in campaigns)
        ):
            raise ForbiddenException("An administrator cannot forfeit or settle a user's funds")

    if user.deletion_requested_at is None:
        user.deletion_requested_at = datetime.now(timezone.utc)
    user.closure_confirmed = True
    user.is_blocked = True
    session.add(user)
    for campaign in campaigns:
        if campaign.status == CampaignStatus.ACTIVE:
            campaign.status = CampaignStatus.PAUSED
            campaign.pause_requested_at = user.deletion_requested_at
            campaign.paused_at = user.deletion_requested_at
            retained = await _campaign_open_assignment_budget(session, campaign.id)
            await _release_campaign_budget_to(
                session, campaign, retained, f"Pause closing account campaign {campaign.id}"
            )
    await session.commit()
    await _revoke_user_access(session, redis_client, user)

    logger.info("user_deletion_requested", user_id=str(user.id))
    return _user_read_with_plaintext_email(user)

async def change_account_status(session: db_session, activate_token:str):

    try:
        payload = decode_token(activate_token)
    except Exception as e:
        logger.warning("token_decode_failed", error=str(e))
        raise InvalidTokenException()

    if payload.get("typ") != TokenTypes.ACTIVATE:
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
        return {"message": "If an account with that email exists, a password reset link has been sent."}

    token = create_token(
        user.id,
        user.username,
        TokenTypes.CHANGE_PASSWORD,
        timedelta(
            minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES
        ),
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

    try:
        payload = decode_token(password_change_token)
    except Exception as e:
        logger.warning("token_decode_failed", error=str(e))
        raise InvalidTokenException()

    if payload.get("typ") != TokenTypes.CHANGE_PASSWORD:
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
                json.dumps(
                    {
                        "id": str(user.id),
                        "username": user.username,
                        "roles": [getattr(role, "value", role) for role in user.roles],
                        "is_superuser": user.is_superuser,
                        "session_id": str(api_key.id),
                        "is_totp_enabled": user.is_totp_enabled,
                        "avatar_url": "/api/users/me/avatar" if user.avatar_url else None,
                        "is_blocked": user.is_blocked,
                    }
                ),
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

    result = await session.exec(select(QualityMetric).where(QualityMetric.user_id == user_id))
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