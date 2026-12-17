from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from sqlmodel import select

from src.app.core.exceptions import ForbiddenException
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_session
from src.app.deps.users import (
    AuthenticatedIntegrationUser,
    CurrentUser,
    WorkerUser,
)
from src.app.modules.auth.models.Users import Role
from src.app.modules.monitoring.models.AccessLog import AccessLog, Action
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignmentStatus,
)
from backend.src.app.modules.tasks.services.export.export import fetch_task_result
from backend.src.app.modules.tasks.services.task.task_assignment_crud import (
    can_review_assignment,
    fetch_task_assignment_by_id,
)
from backend.src.app.modules.tasks.services.task.task_assignment_service import (
    fetch_task_assignment_view,
)

from src.app.modules.tasks.routers.assignment_access import (
    _active_assignment_expiry,
    _require_assignment_access,
    _ttl_until,
)

router = APIRouter()


@router.get("/{assignment_id}/files/{resource_id}")
async def get_assignment_file(
    session: db_session, user: CurrentUser, assignment_id: UUID, resource_id: UUID
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    owns_assignment = await _require_assignment_access(
        session, assignment, user, "You do not have access to review this assignment"
    )
    expires_at = _active_assignment_expiry(assignment) if owns_assignment else None
    access_user_id = user.user_id if owns_assignment else None
    resource = await fetch_task_assignment_view(
        session, assignment_id, access_user_id, resource_id=resource_id
    )
    if not isinstance(resource, str):
        raise HTTPException(status_code=404, detail="Resource not found")
    session.add(
        AccessLog(
            file_id=resource_id,
            user_id=user.user_id,
            action=Action.OPEN_FILE,
        )
    )
    await session.commit()
    return RedirectResponse(
        await object_storage.presigned_download_url(
            resource,
            expires_in_seconds=_ttl_until(expires_at) if expires_at else None,
        ),
        status_code=307,
    )


@router.get("/{assignment_id}/response-files/{file_id}")
async def get_assignment_response_file(
    session: db_session,
    user: AuthenticatedIntegrationUser,
    assignment_id: UUID,
    file_id: UUID,
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    expires_at = None
    if user.auth_method == "api_key":
        if (
            assignment.task_id is None
            or assignment.status != TaskAssignmentStatus.ACCEPTED
        ):
            raise HTTPException(status_code=404, detail="Result file not found")
        await fetch_task_result(session, assignment.task_id, user.user_id)
    elif assignment.worker_id == user.user_id:
        if not user.is_superuser and Role.WORKER not in user.roles:
            raise ForbiddenException(
                "The worker role is required to access this assignment"
            )
        expires_at = _active_assignment_expiry(assignment)
    elif not await can_review_assignment(
        session,
        assignment,
        user.user_id,
        user.roles,
        user.is_superuser,
    ):
        raise ForbiddenException("You do not have access to this assignment")
    file_result = await session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.id == file_id,
            AssignmentResponseFile.assignment_id == assignment_id,
        )
    )
    response_file = file_result.one_or_none()
    if response_file is None:
        raise HTTPException(status_code=404, detail="Response file not found")
    session.add(
        AccessLog(
            file_id=response_file.id,
            user_id=user.user_id,
            action=Action.OPEN_FILE,
        )
    )
    await session.commit()
    return RedirectResponse(
        await object_storage.presigned_download_url(
            response_file.storage_path,
            expires_in_seconds=_ttl_until(expires_at) if expires_at else None,
        ),
        status_code=307,
    )


@router.delete(
    "/{assignment_id}/response-files/{file_id}",
    status_code=204,
)
async def delete_assignment_response_file(
    session: db_session,
    user: WorkerUser,
    assignment_id: UUID,
    file_id: UUID,
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if assignment.worker_id != user.user_id:
        raise ForbiddenException("You can only remove files from your own assignment")
    _active_assignment_expiry(assignment)
    result = await session.exec(
        select(AssignmentResponseFile).where(
            AssignmentResponseFile.id == file_id,
            AssignmentResponseFile.assignment_id == assignment_id,
        )
    )
    response_file = result.one_or_none()
    if response_file is None:
        raise HTTPException(status_code=404, detail="Response file not found")
    await object_storage.delete(response_file.storage_path)
    await session.delete(response_file)
    await session.commit()
