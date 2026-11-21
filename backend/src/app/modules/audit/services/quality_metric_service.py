from src.app.core.config import settings
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.modules.audit.models.QualityMetric import QualityMetric
from sqlmodel import select
from src.app.modules.auth.services.users_service import block_user
from src.app.modules.auth.models.Users import User
from src.app.modules.tasks.models.TaskAssignments import TaskAssignmentStatus
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment
from uuid import UUID
from datetime import datetime, timezone
from src.app.core.logger import get_logger

logger = get_logger(__name__)

async def calculate_rejection_rate(rejected_tasks: int, total_tasks: int) -> float:
    return rejected_tasks / total_tasks if total_tasks > 0 else 0.0


async def update_quality_metric(
    session: AsyncSession,
    user_id: UUID,
    final_status: TaskAssignmentStatus,
) -> QualityMetric:
    result = await session.exec(
        select(QualityMetric).where(QualityMetric.user_id == user_id)
    )
    metric = result.one_or_none()
    if metric is None:
        metric = QualityMetric(user_id=user_id)
        session.add(metric)

    if final_status in (
        TaskAssignmentStatus.ACCEPTED,
        TaskAssignmentStatus.REJECTED,
        TaskAssignmentStatus.EXPIRED,
    ):
        metric.total_tasks += 1

    if final_status == TaskAssignmentStatus.REJECTED:
        metric.rejected_tasks += 1

    metric.rejection_rate = await calculate_rejection_rate(
        metric.rejected_tasks,
        metric.total_tasks,
    )
    metric.blocked = (
        metric.total_tasks >= settings.MIN_RANKING_TASK_NUMBER
        and metric.rejection_rate >= settings.MAX_REJECTION_RATE
    )

    if metric.blocked:
        user = await session.get(User, user_id)
        if user is not None:
            user.is_blocked = True
            session.add(user)
            logger.warning(
                "user_blocked_quality_threshold",
                user_id=str(user_id),
                rejection_rate=metric.rejection_rate,
                rejected_tasks=metric.rejected_tasks,
                total_tasks=metric.total_tasks,
            )

    session.add(metric)
    return metric


async def update_quality_metric_for_assignment(
    session: AsyncSession,
    assignment: TaskAssignment,
    final_status: TaskAssignmentStatus,
) -> QualityMetric | None:
    if assignment.quality_processed_at is not None:
        return None

    metric = await update_quality_metric(session, assignment.worker_id, final_status)
    assignment.quality_processed_at = datetime.now(timezone.utc)
    session.add(assignment)
    return metric

async def block_users_if_rejection_rate_too_high(session: AsyncSession):

    result = await session.exec(
        select(QualityMetric)
        .where(
            QualityMetric.rejection_rate >= settings.MAX_REJECTION_RATE,
            QualityMetric.total_tasks >= settings.MIN_RANKING_TASK_NUMBER,
            QualityMetric.blocked == False,
        )
    )
    users_to_block = result.all()

    for user in users_to_block:
        await block_user(session, user.user_id)