from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.config import settings
from src.app.core.exceptions import RankingNotFoundException
from src.app.core.logger import get_logger
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.auth.models.Users import User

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
        select(QualityMetric, User.username)
        .join(User, User.id == QualityMetric.user_id)
        .where(
            QualityMetric.total_tasks >= settings.MIN_RANKING_TASK_NUMBER,
            QualityMetric.blocked.is_(False),
            User.deletion_requested_at.is_(None),
            User.is_anonymized.is_(False),
        )
        .order_by(QualityMetric.rejection_rate.asc())
    )
    return [
        {
            "user_id": metric.user_id,
            "username": username,
            "rejection_rate": metric.rejection_rate,
            "rejected_tasks": metric.rejected_tasks,
            "total_tasks": metric.total_tasks,
            "blocked": metric.blocked,
        }
        for metric, username in result.all()
    ]