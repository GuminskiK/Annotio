from uuid import UUID

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlmodel import select

from src.app.core.exceptions import ForbiddenException
from src.app.core.storage import object_storage
from src.app.deps.dbs import db_session
from src.app.deps.users import CurrentUser
from src.app.modules.monitoring.models.AccessLog import AccessLog, Action
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.auth.models.Users import Role
from src.app.modules.tasks.models.TaskAssignments import (
    AssignmentHistoryRead,
    AssignmentStats,
    AuditorReviewQueueItem,
    TaskAssignmentRead,
    TaskAssignmentSafeRead,
)
from src.app.modules.tasks.models.TaskViews import (
    TaskAssignmentView,
    TaskReserveRequest,
)
from src.app.modules.tasks.services.task_assignment_change_status import (
    accept_task_assignment,
    auditor_won_dispute,
    dispute_rejection,
    reject_task_assignment,
)
from src.app.modules.tasks.services.task_assignment_crud import (
    can_review_assignment,
    fetch_auditor_review_queue,
    fetch_my_assignment_history,
    fetch_my_assignment_stats,
    fetch_task_assignment_by_id,
    fetch_user_task_assignments,
)
from src.app.modules.tasks.services.task_assignment_service import (
    fetch_task_assignment_by_token,
    fetch_task_assignment_view,
    reserve_task,
    submit_task_assignment,
    upload_assignment_response_file,
)

router = APIRouter(prefix="/task_assignments", tags=["task_assignments"])

@router.get("/mine", response_model=list[AssignmentHistoryRead])
async def get_my_assignments(session: db_session, user: CurrentUser):
    return await fetch_my_assignment_history(session, user.user_id)


@router.get("/mine/stats", response_model=AssignmentStats)
async def get_my_assignment_stats(session: db_session, user: CurrentUser):
    return await fetch_my_assignment_stats(session, user.user_id)


@router.get("/review-queue", response_model=list[AuditorReviewQueueItem])
async def get_auditor_review_queue(session: db_session, user: CurrentUser):
    if not user.is_superuser and Role.AUDITOR not in user.roles:
        raise ForbiddenException("The auditor role is required to view the review queue")
    return await fetch_auditor_review_queue(session, user.user_id)


@router.get("/users/{user_id}", response_model=list[TaskAssignmentSafeRead])
async def get_task_assignments(session: db_session, user: CurrentUser, user_id: UUID):
    if user.user_id != user_id and not user.is_superuser:
        raise ForbiddenException("You can only view your own assignments")
    return await fetch_user_task_assignments(session, user_id)

@router.get("/{task_assignment_id}", response_model=TaskAssignmentSafeRead)
async def get_task_assignment(session: db_session, user: CurrentUser, task_assignment_id: UUID):
    assignment = await fetch_task_assignment_by_id(session, task_assignment_id)
    if assignment.worker_id != user.user_id and not await can_review_assignment(
        session,
        assignment,
        user.user_id,
        user.roles,
        user.is_superuser,
    ):
        raise ForbiddenException("You do not have access to this assignment")
    return assignment



@router.post("/reserve", response_model=TaskAssignmentRead, status_code=201)
async def post_reserve_task(session: db_session, user: CurrentUser, request: TaskReserveRequest):
    return await reserve_task(session, request.task_id, user.user_id)


@router.get("/{assignment_id}/view", response_model=TaskAssignmentView)
async def get_assignment_view(session: db_session, user: CurrentUser, assignment_id: UUID):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if assignment.worker_id != user.user_id and not await can_review_assignment(
        session,
        assignment,
        user.user_id,
        user.roles,
        user.is_superuser,
    ):
        raise ForbiddenException("You do not have access to review this assignment")
    access_user_id = user.user_id if assignment.worker_id == user.user_id else None
    return await fetch_task_assignment_view(session, assignment_id, access_user_id)


@router.get("/{assignment_id}/files/{resource_id}")
async def get_assignment_file(session: db_session, user: CurrentUser, assignment_id: UUID, resource_id: UUID):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if assignment.worker_id != user.user_id and not await can_review_assignment(
        session,
        assignment,
        user.user_id,
        user.roles,
        user.is_superuser,
    ):
        raise ForbiddenException("You do not have access to review this assignment")
    access_user_id = user.user_id if assignment.worker_id == user.user_id else None
    resource = await fetch_task_assignment_view(session, assignment_id, access_user_id, resource_id=resource_id)
    if not isinstance(resource, str):
        raise HTTPException(status_code=404, detail="Resource not found")
    data, content_type = await object_storage.download(resource)
    session.add(
        AccessLog(
            file_id=resource_id,
            user_id=user.user_id,
            action=Action.OPEN_FILE,
        )
    )
    await session.commit()
    return Response(content=data, media_type=content_type)

@router.post("/{assignment_id}/response-files")
async def post_assignment_response_file(
    session: db_session,
    user: CurrentUser,
    assignment_id: UUID,
    question_key: str = Form("answer", max_length=100),
    file: UploadFile = File(...),
):
    return await upload_assignment_response_file(
        session,
        assignment_id,
        user.user_id,
        question_key,
        file,
    )


@router.get("/{assignment_id}/response-files/{file_id}")
async def get_assignment_response_file(
    session: db_session,
    user: CurrentUser,
    assignment_id: UUID,
    file_id: UUID,
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if assignment.worker_id != user.user_id and not await can_review_assignment(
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
    data, content_type = await object_storage.download(response_file.storage_path)
    session.add(
        AccessLog(
            file_id=response_file.id,
            user_id=user.user_id,
            action=Action.OPEN_FILE,
        )
    )
    await session.commit()
    return Response(
        content=data,
        media_type=content_type,
        headers={"Content-Disposition": "inline"},
    )

@router.post("/{token}", response_model=TaskAssignmentRead)
async def post_fetch_task_assignment_by_token(session: db_session, token: str, user: CurrentUser):
    return await fetch_task_assignment_by_token(session, token, user.user_id)

@router.post("/submit/{token}", response_model=TaskAssignmentRead)
async def post_submit_task_assignment(session: db_session, token: str, result_data_json: dict, user: CurrentUser):
    return await submit_task_assignment(session, token, user.user_id, result_data_json)



@router.post("/accept/{assignment_id}", response_model=TaskAssignmentRead)
async def post_accept_task_assignment(session: db_session, assignment_id: UUID, user: CurrentUser):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if not await can_review_assignment(session, assignment, user.user_id, user.roles, user.is_superuser):
        raise ForbiddenException("You do not have permission to review this assignment")
    return await accept_task_assignment(session, assignment_id)

@router.post("/reject/{assignment_id}", response_model=TaskAssignmentRead)
async def post_reject_task_assignment(session: db_session, assignment_id: UUID, user: CurrentUser):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if not await can_review_assignment(session, assignment, user.user_id, user.roles, user.is_superuser):
        raise ForbiddenException("You do not have permission to review this assignment")
    return await reject_task_assignment(session, assignment_id)

@router.post("/dispute/{assignment_id}", response_model=TaskAssignmentRead)
async def post_dispute_rejection(
    session: db_session,
    assignment_id: UUID,
    user: CurrentUser,
    worker_reason: str = Body(..., embed=True),
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if assignment.worker_id != user.user_id:
        raise ForbiddenException("You can only dispute your own assignment")
    return await dispute_rejection(session, assignment_id, worker_reason)

@router.post("/auditor_won_dispute/{assignment_id}", response_model=TaskAssignmentRead)
async def post_auditor_won_dispute(session: db_session, assignment_id: UUID, user: CurrentUser):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if not await can_review_assignment(session, assignment, user.user_id, user.roles, user.is_superuser):
        raise ForbiddenException("You do not have permission to resolve this dispute")
    return await auditor_won_dispute(session, assignment_id)




