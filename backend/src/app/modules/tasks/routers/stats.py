from uuid import UUID

from fastapi import APIRouter
from src.app.modules.tasks.services.stats import fetch_campaign_stats, fetch_task_stats
from src.app.modules.tasks.models.Stats import CampaignStats, TaskStats
from src.app.deps.dbs import db_session
from src.app.deps.users import RequesterIntegrationUser

router = APIRouter(prefix="/stats", tags=["stats"])

@router.get("/campaign/{campaign_id}", response_model=CampaignStats)
async def get_campaign_stats(
    campaign_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await fetch_campaign_stats(session, campaign_id, user.user_id)

@router.get("/task/{task_id}", response_model=TaskStats)
async def get_task_stats(
    task_id: UUID,
    user: RequesterIntegrationUser,
    session: db_session,
):
    return await fetch_task_stats(session, task_id, user.user_id)

