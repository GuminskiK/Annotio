from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID

from sqlmodel import Sequence, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.core.exceptions import RankingNotFoundException
from src.app.core.config import settings
from src.app.core.logger import get_logger

logger = get_logger(__name__)

async def fetch_user_ranking(
    session: AsyncSession,
    user_id: UUID
) -> QualityMetric:
    result = await session.exec(
        select(QualityMetric)
        .where(
            QualityMetric.user_id == user_id,
        )
    )
    ranking = result.one_or_none()
    if ranking is None:
        logger.warning("ranking_fetch_failed", user_id=str(user_id))
        raise RankingNotFoundException()
    return ranking


async def fetch_ranking(
    session: AsyncSession,
):
    result = await session.exec(
        select(QualityMetric)
        .where(
            QualityMetric.total_tasks >= settings.MIN_RANKING_TASK_NUMBER,
            QualityMetric.blocked == False,
        )
        .order_by(QualityMetric.rejection_rate.asc())
    )
    ranking = result.all()
    if ranking is None:
        raise RankingNotFoundException()
    return ranking