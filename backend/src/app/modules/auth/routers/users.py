
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Body, File, Request, Response, UploadFile
from fastapi.responses import Response as FileResponse

from src.app.core.config import settings
from src.app.core.exceptions import ForbiddenException
from src.app.core.rate_limiting import limiter
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_session, redis_client
from src.app.deps.users import AdminUser, CurrentUser
from src.app.modules.auth.models.CurrentUserContext import CurrentUserContext
from src.app.modules.auth.models.Users import (
    NewPasswordModel,
    Role,
    UserAccessUpdate,
    UserCreate,
    UserRead,
    UserUpdate,
)
from src.app.modules.auth.services.users_service import (
    change_account_status,
    change_password,
    change_user_role,
    create_user,
    fetch_all_users,
    fetch_user_by_id,
    remove_user,
    send_change_password_mail,
    set_user_blocked,
    update_user,
    update_user_access,
    upload_avatar,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.post("", response_model=UserRead, status_code=201)
@limiter.limit(settings.REGISTRATION_RATE_LIMIT)
async def post_user(
    request: Request,
    session: db_session,
    user: UserCreate,
    background_tasks: BackgroundTasks,
):

    return await create_user(session, user, background_tasks)

@router.get("", response_model=list[UserRead])
async def get_all_users(session: db_session, admin: AdminUser):

    return await fetch_all_users(session)

@router.get("/me", response_model=CurrentUserContext)
async def get_current_user( current_user: CurrentUser):
    return current_user


@router.post("/forgot_password")
@limiter.limit(settings.PASSWORD_RESET_REQUEST_RATE_LIMIT)
async def forgot_password(
    request: Request,
    session: db_session,
    redis: redis_client,
    background_tasks: BackgroundTasks,
    email: str = Body(..., embed=True),
):
    await send_change_password_mail(session, redis, email, background_tasks)
    return {"message": "If an account with that email exists, a password reset link has been sent."}


@router.patch("/change_password/{password_change_token}")
@limiter.limit(settings.PASSWORD_RESET_RATE_LIMIT)
async def patch_password(
    request: Request,
    session: db_session,
    redis: redis_client,
    password_change_token: str,
    payload: NewPasswordModel,
):
    await change_password(session, redis, password_change_token, payload.plain_password)
    return {"message": "Password has been successfully changed."}

@router.get("/{user_id}", response_model=UserRead)
async def get_user(session: db_session, user_id: UUID, admin: AdminUser):

    return await fetch_user_by_id(session, user_id)


@router.patch("/me", response_model=UserRead)
async def patch_user(
    redis: redis_client,
    session: db_session, 
    user: UserUpdate, 
    current_user: CurrentUser,
):

    return await update_user(redis, session, user, current_user.user_id)

@router.patch("/{user_id}", response_model=UserRead)
async def patch_user_admin(
    redis: redis_client,
    session: db_session, 
    user: UserUpdate, 
    admin: AdminUser,
    user_id: UUID,
):

    return await update_user(redis, session, user, user_id)

@router.patch("/{user_id}/blocked", response_model=UserRead)
async def patch_user_blocked(
    redis: redis_client,
    session: db_session,
    user_id: UUID,
    admin: AdminUser,
    is_blocked: bool = Body(..., embed=True),
):
    return await set_user_blocked(session, redis, user_id, is_blocked)


@router.patch("/{user_id}/roles", response_model=UserRead)
async def add_user_role(
    redis: redis_client,
    session: db_session,
    user_id: UUID,
    access: UserAccessUpdate,
    admin: AdminUser,
):
    return await update_user_access(redis, session, user_id, access)


@router.patch("/me/access", response_model=UserRead)
async def patch_user_access(
    redis: redis_client,
    session: db_session,
    current_user: CurrentUser,
    access: UserAccessUpdate,
):
    if access.role not in (Role.REQUESTER, Role.AUDITOR):
        raise ForbiddenException("You can only add the requester or auditor role to your own account")
    return await update_user_access(redis, session, current_user.user_id, access)

@router.delete("/me", response_model=UserRead)
async def delete_user(
    session: db_session,
    redis: redis_client,
    user: CurrentUser,
    confirm_forfeit: bool = Body(..., embed=True),
):
    if not confirm_forfeit:
        raise ForbiddenException("Confirmation of remaining funds transfer is required")

    return await remove_user(redis, session, user.user_id)

@router.delete("/{user_id}", response_model=UserRead)
async def delete_user_admin(
    session: db_session, redis: redis_client, user_id: UUID, admin: AdminUser
):

    return await remove_user(redis, session, user_id, is_admin=True)

@router.post("/me/avatar")
async def upload_avatar_route(
    redis: redis_client,
    session: db_session,
    user: CurrentUser,
    file: UploadFile = File(...), 
):
   
    result = await upload_avatar(redis, session, user, file)
    return result


@router.get("/me/avatar")
async def get_current_user_avatar(session: db_session, user: CurrentUser):
    current_user = await fetch_user_by_id(session, user.user_id)
    if not current_user.avatar_url:
        return Response(status_code=404)
    data, content_type = await object_storage.download(current_user.avatar_url)
    return FileResponse(content=data, media_type=content_type)

@router.patch("/change_role/{user_id}")
async def patch_change_user_role(
    redis: redis_client,
    session: db_session, 
    user_id: UUID, 
    is_superuser: bool,
    admin: AdminUser
):
    result = await change_user_role(redis, session, user_id, is_superuser)
    return result

@router.patch("/activate/{activate_token}", response_model=UserRead)
async def activate_account(session: db_session, activate_token: str):

    return await change_account_status(session, activate_token)
