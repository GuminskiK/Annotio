import asyncio
import os
import shutil
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from src.app.deps.dbs import redis_client
from src.app.core.logger import get_logger

logger = get_logger(__name__)


def check_disk(min_free_percent: float = 10.0) -> tuple[bool, dict]:
    total, _, free = shutil.disk_usage(os.path.abspath(os.sep))
    free_pct = round(free / total * 100, 2)

    healthy = free_pct >= min_free_percent
    if healthy:
        logger.info("disk_health_check_completed", free_percent=free_pct)
    else:
        logger.warning("disk_health_check_failed", free_percent=free_pct)
    return healthy, {
        "free_percent": free_pct,
    }


async def check_db(
    session: AsyncSession,
    timeout: int = 3,
) -> tuple[bool, Any]:
    try:
        await asyncio.wait_for(
            session.execute(text("SELECT 1")),
            timeout=timeout,
        )
        logger.info("database_health_check_completed")
        return True, None
    except Exception as exc:
        logger.error("database_health_check_failed", error=str(exc))
        return False, str(exc)


async def check_redis(
    session: redis_client,
    timeout: int = 3,
) -> tuple[bool, Any]:
    try:
        await asyncio.wait_for(session.ping(), timeout=timeout)
        logger.info("redis_health_check_completed")
        return True, None
    except Exception as exc:
        logger.error("redis_health_check_failed", error=str(exc))
        return False, str(exc)