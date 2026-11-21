from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from src.app.deps.dbs import db_session
from src.app.deps.users import CurrentUser
from src.app.modules.auth.models.Users import Role

from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.audit.services.ranking_service import fetch_ranking, fetch_user_ranking

router = APIRouter(prefix="/ranking", tags=["ranking"])

@router.get("/{user_id}", response_model=QualityMetric)
async def get_user_ranking(session: db_session, user_id: UUID):
    return await fetch_user_ranking(session, user_id)

@router.get("", response_model=list[QualityMetric])
async def get_ranking(session: db_session):
    return await fetch_ranking(session)