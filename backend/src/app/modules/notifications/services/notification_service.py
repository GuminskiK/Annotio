from datetime import datetime, timezone
from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import UserNotFoundException
from src.app.core.logger import get_logger
from src.app.modules.auth.models.Users import User
from src.app.modules.notifications.models.Notifications import (
    Notification,
    NotificationSendRequest,
    NotificationTarget,
)

logger = get_logger(__name__)


async def send_notification(
    session: AsyncSession,
    sender_user_id: UUID,
    request: NotificationSendRequest,
) -> int:
    if request.target == NotificationTarget.USER:
        recipient = await session.get(User, request.user_id)
        if recipient is None:
            raise UserNotFoundException()
        recipients = [recipient]
    else:
        users_result = await session.exec(select(User))
        users = users_result.all()
        if request.target == NotificationTarget.ROLE:
            recipients = [
                user for user in users
                if request.role in user.roles
            ]
        else:
            recipients = list(users)

    session.add_all(
        [
            Notification(
                recipient_user_id=recipient.id,
                sender_user_id=sender_user_id,
                message=request.message,
            )
            for recipient in recipients
        ]
    )
    await session.commit()
    logger.info(
        "notifications_sent",
        sender_user_id=str(sender_user_id),
        target=request.target.value,
        role=request.role.value if request.role else None,
        recipient_user_id=str(request.user_id) if request.user_id else None,
        recipient_count=len(recipients),
    )
    return len(recipients)


async def list_user_notifications(
    session: AsyncSession,
    user_id: UUID,
    limit: int = 100,
) -> list[Notification]:
    result = await session.exec(
        select(Notification)
        .where(Notification.recipient_user_id == user_id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    return list(result.all())


async def count_unread_notifications(
    session: AsyncSession,
    user_id: UUID,
) -> int:
    from sqlmodel import func

    result = await session.exec(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.recipient_user_id == user_id,
            Notification.read_at.is_(None),
        )
    )
    return result.one()


async def mark_notification_read(
    session: AsyncSession,
    user_id: UUID,
    notification_id: UUID,
) -> Notification | None:
    result = await session.exec(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.recipient_user_id == user_id,
        )
    )
    notification = result.one_or_none()
    if notification is None:
        return None

    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        session.add(notification)
        await session.commit()
        await session.refresh(notification)
        logger.info(
            "notification_marked_read",
            notification_id=str(notification.id),
            recipient_user_id=str(user_id),
        )
    return notification
