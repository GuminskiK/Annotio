from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body

from src.app.core.exceptions import BadRequestException, ForbiddenException
from src.app.deps.dbs import db_session
from src.app.deps.users import (
    AdminUser,
    AuditorUser,
    CurrentUser,
    WorkerUser,
)
from src.app.modules.tasks.models.TaskAssignments import (
    AdminDisputeQueueItem,
    AssignmentHistoryRead,
    AssignmentStats,
    AuditorReviewQueueItem,
    TaskAssignmentRead,
    TaskAssignmentSafeRead,
)
from src.app.modules.tasks.models.TaskViews import (
    TaskAssignmentDraftRead,
    TaskAssignmentDraftUpdate,
    TaskAssignmentView,
    TaskReserveRequest,
)
from src.app.modules.tasks.routers.assignment_access import (
    _active_assignment_expiry,
    _require_assignment_access,
)
from src.app.modules.tasks.routers.assignment_files import (
    router as assignment_files_router,
)
from src.app.modules.tasks.services.task.task_assignment_change_status import (
    accept_task_assignment,
    auditor_won_dispute,
    dispute_rejection,
    reject_task_assignment,
    worker_won_dispute,
)
from src.app.modules.tasks.services.task.task_assignment_crud import (
    can_review_assignment,
    fetch_admin_dispute,
    fetch_admin_dispute_queue,
    fetch_auditor_review_queue,
    fetch_my_assignment_history,
    fetch_my_assignment_stats,
    fetch_task_assignment_by_id,
    fetch_user_task_assignments,
)
from src.app.modules.tasks.services.task.task_assignment_service import (
    fetch_task_assignment_view,
    reserve_task,
    save_task_assignment_draft,
    submit_task_assignment,
)

router = APIRouter(prefix="/task_assignments", tags=["task_assignments"])


@router.get("/mine", response_model=list[AssignmentHistoryRead])
async def get_my_assignments(session: db_session, user: WorkerUser):
    return await fetch_my_assignment_history(session, user.user_id)


@router.get("/mine/stats", response_model=AssignmentStats)
async def get_my_assignment_stats(session: db_session, user: WorkerUser):
    return await fetch_my_assignment_stats(session, user.user_id)


@router.get("/review-queue", response_model=list[AuditorReviewQueueItem])
async def get_auditor_review_queue(session: db_session, user: AuditorUser):
    return await fetch_auditor_review_queue(session, user.user_id)


@router.get(
    "/admin-disputes",
    response_model=list[AdminDisputeQueueItem],
)
async def get_admin_dispute_queue(session: db_session, _user: AdminUser):
    return await fetch_admin_dispute_queue(session)


@router.get(
    "/admin-disputes/{assignment_id}",
    response_model=AdminDisputeQueueItem,
)
async def get_admin_dispute(
    session: db_session,
    _user: AdminUser,
    assignment_id: UUID,
):
    return await fetch_admin_dispute(session, assignment_id)


@router.post(
    "/admin-disputes/{assignment_id}/resolve",
    response_model=TaskAssignmentRead,
)
async def resolve_admin_dispute(
    session: db_session,
    _user: AdminUser,
    assignment_id: UUID,
    decision: Literal["worker_won", "auditor_won"] = Body(..., embed=True),
):
    await fetch_admin_dispute(session, assignment_id)
    if decision == "worker_won":
        return await worker_won_dispute(session, assignment_id)
    return await auditor_won_dispute(session, assignment_id)


@router.get("/users/{user_id}", response_model=list[TaskAssignmentSafeRead])
async def get_task_assignments(session: db_session, user: WorkerUser, user_id: UUID):
    if user.user_id != user_id and not user.is_superuser:
        raise ForbiddenException("You can only view your own assignments")
    return await fetch_user_task_assignments(session, user_id)


@router.get("/{task_assignment_id}", response_model=TaskAssignmentSafeRead)
async def get_task_assignment(
    session: db_session, user: CurrentUser, task_assignment_id: UUID
):
    assignment = await fetch_task_assignment_by_id(session, task_assignment_id)
    await _require_assignment_access(
        session, assignment, user, "You do not have access to this assignment"
    )
    return assignment


@router.post("/reserve", response_model=TaskAssignmentRead, status_code=201)
async def post_reserve_task(
    session: db_session, user: WorkerUser, request: TaskReserveRequest
):
    return await reserve_task(session, request.task_id, user.user_id)


@router.get("/{assignment_id}/view", response_model=TaskAssignmentView)
async def get_assignment_view(
    session: db_session, user: CurrentUser, assignment_id: UUID
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    owns_assignment = await _require_assignment_access(
        session, assignment, user, "You do not have access to review this assignment"
    )
    if owns_assignment:
        _active_assignment_expiry(assignment)
    access_user_id = user.user_id if owns_assignment else None
    return await fetch_task_assignment_view(session, assignment_id, access_user_id)


@router.put("/{assignment_id}/draft", response_model=TaskAssignmentDraftRead)
async def put_assignment_draft(
    session: db_session,
    user: WorkerUser,
    assignment_id: UUID,
    request: TaskAssignmentDraftUpdate,
):
    assignment = await save_task_assignment_draft(
        session,
        assignment_id,
        user.user_id,
        request.draft_data_json,
    )
    if assignment.draft_updated_at is None:
        raise RuntimeError("Draft timestamp missing after successful save")
    return TaskAssignmentDraftRead(draft_updated_at=assignment.draft_updated_at)


@router.post("/submit/{assignment_id}", response_model=TaskAssignmentRead)
async def post_submit_task_assignment(
    session: db_session,
    assignment_id: UUID,
    result_data_json: dict,
    user: WorkerUser,
):
    return await submit_task_assignment(
        session,
        assignment_id,
        user.user_id,
        result_data_json,
    )


@router.post("/accept/{assignment_id}", response_model=TaskAssignmentRead)
async def post_accept_task_assignment(
    session: db_session, assignment_id: UUID, user: CurrentUser
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if not await can_review_assignment(
        session, assignment, user.user_id, user.roles, user.is_superuser
    ):
        raise ForbiddenException("You do not have permission to review this assignment")
    return await accept_task_assignment(session, assignment_id)


@router.post("/reject/{assignment_id}", response_model=TaskAssignmentRead)
async def post_reject_task_assignment(
    session: db_session,
    assignment_id: UUID,
    user: CurrentUser,
    reason: str = Body(..., embed=True, min_length=1, max_length=4000),
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if not await can_review_assignment(
        session, assignment, user.user_id, user.roles, user.is_superuser
    ):
        raise ForbiddenException("You do not have permission to review this assignment")
    if not reason.strip():
        raise BadRequestException("A rejection reason is required")
    return await reject_task_assignment(
        session,
        assignment_id,
        user.user_id,
        reason.strip(),
    )


@router.post("/dispute/{assignment_id}", response_model=TaskAssignmentRead)
async def post_dispute_rejection(
    session: db_session,
    assignment_id: UUID,
    user: WorkerUser,
    worker_reason: str = Body(..., embed=True),
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if assignment.worker_id != user.user_id:
        raise ForbiddenException("You can only dispute your own assignment")
    return await dispute_rejection(session, assignment_id, worker_reason)


@router.post("/auditor_won_dispute/{assignment_id}", response_model=TaskAssignmentRead)
async def post_auditor_won_dispute(
    session: db_session, assignment_id: UUID, user: CurrentUser
):
    assignment = await fetch_task_assignment_by_id(session, assignment_id)
    if not await can_review_assignment(
        session, assignment, user.user_id, user.roles, user.is_superuser
    ):
        raise ForbiddenException("You do not have permission to resolve this dispute")
    return await auditor_won_dispute(session, assignment_id)


router.include_router(assignment_files_router)
