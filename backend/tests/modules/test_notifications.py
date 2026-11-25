import pytest
from sqlmodel import select
from src.app.modules.auth.models.Users import Role
from src.app.modules.notifications.models.Notifications import (
    Notification,
    NotificationSendRequest,
    NotificationTarget,
)
from src.app.modules.notifications.services.notification_service import (
    list_user_notifications,
    mark_notification_read,
    send_notification,
)


@pytest.mark.asyncio
async def test_notification_inbox_api_scopes_and_marks_read(
    authenticated_client,
    db_session,
    user,
    requester_user,
):
    notification = Notification(
        recipient_user_id=user.id,
        sender_user_id=requester_user.id,
        message="A private inbox message.",
    )
    db_session.add(notification)
    await db_session.commit()

    response = authenticated_client.get("/notifications/me")
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["message"] == "A private inbox message."

    unread_count = authenticated_client.get("/notifications/me/unread-count")
    assert unread_count.status_code == 200
    assert unread_count.json() == 1

    marked_read = authenticated_client.patch(f"/notifications/{notification.id}/read")
    assert marked_read.status_code == 200
    assert marked_read.json()["read_at"] is not None

    unread_count = authenticated_client.get("/notifications/me/unread-count")
    assert unread_count.json() == 0


@pytest.mark.asyncio
async def test_admin_can_send_to_selected_user(db_session, user, requester_user):
    sent_count = await send_notification(
        db_session,
        requester_user.id,
        NotificationSendRequest(
            target=NotificationTarget.USER,
            user_id=user.id,
            message="Scheduled maintenance tonight.",
        ),
    )

    notifications = await list_user_notifications(db_session, user.id)
    requester_notifications = await list_user_notifications(db_session, requester_user.id)

    assert sent_count == 1
    assert len(notifications) == 1
    assert notifications[0].message == "Scheduled maintenance tonight."
    assert requester_notifications == []


@pytest.mark.asyncio
async def test_admin_can_send_to_role_or_everyone(db_session, user, requester_user):
    role_count = await send_notification(
        db_session,
        requester_user.id,
        NotificationSendRequest(
            target=NotificationTarget.ROLE,
            role=Role.WORKER,
            message="Message for workers.",
        ),
    )
    all_count = await send_notification(
        db_session,
        requester_user.id,
        NotificationSendRequest(
            target=NotificationTarget.ALL,
            message="Message for everyone.",
        ),
    )

    assert role_count == 1
    assert all_count == 2
    assert len(await list_user_notifications(db_session, user.id)) == 2
    assert len(await list_user_notifications(db_session, requester_user.id)) == 1


@pytest.mark.asyncio
async def test_users_can_only_mark_their_own_notifications_read(
    db_session,
    user,
    requester_user,
):
    await send_notification(
        db_session,
        requester_user.id,
        NotificationSendRequest(
            target=NotificationTarget.USER,
            user_id=user.id,
            message="Your account is ready.",
        ),
    )
    result = await db_session.exec(
        select(Notification).where(Notification.recipient_user_id == user.id)
    )
    notification = result.one()

    assert await mark_notification_read(
        db_session,
        requester_user.id,
        notification.id,
    ) is None

    marked = await mark_notification_read(db_session, user.id, notification.id)
    assert marked is not None
    assert marked.read_at is not None
