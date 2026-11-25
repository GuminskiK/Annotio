from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from src.app.deps.dbs import db_session
from src.app.deps.users import AdminUser, CurrentUser
from src.app.modules.notifications.models.Notifications import (
    NotificationRead,
    NotificationSendRequest,
    NotificationSendResult,
)
from src.app.modules.notifications.services.notification_service import (
    count_unread_notifications,
    list_user_notifications,
    mark_notification_read,
    send_notification,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("/me", response_model=list[NotificationRead])
async def get_my_notifications(
    session: db_session,
    user: CurrentUser,
    limit: int = Query(default=100, ge=1, le=200),
):
    return await list_user_notifications(session, user.user_id, limit)


@router.get("/me/unread-count", response_model=int)
async def get_my_unread_notification_count(session: db_session, user: CurrentUser):
    return await count_unread_notifications(session, user.user_id)


@router.patch("/{notification_id}/read", response_model=NotificationRead)
async def patch_notification_read(
    session: db_session,
    user: CurrentUser,
    notification_id: UUID,
):
    notification = await mark_notification_read(session, user.user_id, notification_id)
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return notification


@router.post("/admin/send", response_model=NotificationSendResult)
async def post_notification(
    session: db_session,
    admin: AdminUser,
    request: NotificationSendRequest,
):
    recipient_count = await send_notification(session, admin.user_id, request)
    return NotificationSendResult(recipient_count=recipient_count)
