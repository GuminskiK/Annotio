from uuid import UUID

from fastapi import APIRouter
from sqlmodel import SQLModel
from src.app.deps.dbs import db_session
from src.app.deps.users import AdminUser, CurrentUser
from src.app.modules.audit.models.QualityMetric import QualityMetric, QualityMetricRead
from src.app.modules.audit.services.ranking_service import (
    fetch_ranking,
    fetch_user_ranking,
)

router = APIRouter(prefix="/ranking", tags=["ranking"])


class RankingEntry(SQLModel):
    user_id: UUID
    username: str
    rejection_rate: float
    rejected_tasks: int
    total_tasks: int
    blocked: bool


@router.get("/me", response_model=QualityMetricRead)
async def get_my_ranking(session: db_session, user: CurrentUser):
    return await fetch_user_ranking(session, user.user_id)


@router.get("/{user_id}", response_model=QualityMetric)
async def get_user_ranking(session: db_session, user_id: UUID, admin: AdminUser):
    return await fetch_user_ranking(session, user_id)


@router.get("", response_model=list[RankingEntry])
async def get_ranking(session: db_session, admin: AdminUser):
    return await fetch_ranking(session)