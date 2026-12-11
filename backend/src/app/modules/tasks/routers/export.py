from uuid import UUID

from fastapi import APIRouter
from src.app.modules.tasks.services.export import fetch_task_result, fetch_campaign_result
from src.app.deps.dbs import db_session
from src.app.deps.users import RequesterIntegrationUser

router = APIRouter(prefix="/export", tags=["stats"])

@router.get("/campaign/{campaign_id}", response_model=dict)
async def get_campaign_stats(
    campaign_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await fetch_campaign_result(session, campaign_id, user.user_id)

@router.get("/task/{task_id}", response_model=dict)
async def get_task_stats(
    task_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await fetch_task_result(session, task_id, user.user_id)

