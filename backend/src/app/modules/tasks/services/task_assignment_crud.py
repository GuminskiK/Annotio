from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.core.exceptions import TaskAssignmentNotFoundException
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment
from src.app.core.logger import get_logger

logger = get_logger(__name__)


async def fetch_task_assignment_by_id(session: AsyncSession, task_assignment_id: UUID):

    result = await session.exec(select(TaskAssignment).where(TaskAssignment.id == task_assignment_id))
    task_assignment = result.one_or_none()

    if not task_assignment:
        logger.warning("task_assignment_fetch_failed", assignment_id=str(task_assignment_id))
        raise TaskAssignmentNotFoundException()

    return task_assignment


async def fetch_user_task_assignments(session: AsyncSession, worker_id: UUID):

    result = await session.exec(select(TaskAssignment).where(TaskAssignment.worker_id == worker_id))
    return result.all()