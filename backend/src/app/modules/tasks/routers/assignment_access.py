from datetime import datetime, timezone

from fastapi import HTTPException
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.datetime_utils import as_utc
from src.app.core.exceptions import ForbiddenException
from src.app.modules.auth.models.CurrentUserContext import CurrentUserContext
from src.app.modules.auth.models.Users import Role
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from backend.src.app.modules.tasks.services.task.task_assignment_crud import can_review_assignment


def _active_assignment_expiry(assignment) -> datetime:
    expires_at = as_utc(assignment.expires_at)
    if assignment.status != TaskAssignmentStatus.RESERVED or expires_at <= datetime.now(
        timezone.utc
    ):
        raise HTTPException(status_code=404, detail="Assignment is no longer active")
    return expires_at


def _ttl_until(expires_at: datetime) -> int:
    ttl = min(
        settings.S3_PRESIGNED_URL_TTL_SECONDS,
        int((expires_at - datetime.now(timezone.utc)).total_seconds()),
    )
    if ttl <= 0:
        raise HTTPException(status_code=404, detail="Assignment is no longer active")
    return ttl


async def _require_assignment_access(
    session: AsyncSession,
    assignment: TaskAssignment,
    user: CurrentUserContext,
    denied_message: str,
) -> bool:
    owns_assignment = assignment.worker_id == user.user_id
    if owns_assignment and not user.is_superuser and Role.WORKER not in user.roles:
        raise ForbiddenException(
            "The worker role is required to access this assignment"
        )
    if not owns_assignment and not await can_review_assignment(
        session, assignment, user.user_id, user.roles, user.is_superuser
    ):
        raise ForbiddenException(denied_message)
    return owns_assignment
