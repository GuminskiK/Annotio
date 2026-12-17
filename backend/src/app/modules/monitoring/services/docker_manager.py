from typing import Any

import aiodocker
from src.app.core.config import settings
from src.app.core.exceptions import (
    ContainerNotFoundException,
    FailedToExecuteActionOnContainerException,
    FailedToGetContainersStatsException,
    ForbiddenFromManagingThisContainerException,
)
from src.app.core.logger import get_logger

logger = get_logger(__name__)


class DockerManager:
    def __init__(self) -> None:
        self.allowed_project = settings.COMPOSE_PROJECT_NAME.lower()

    def _is_project_container(self, container_data: dict[str, Any]) -> bool:
        labels = container_data.get("Labels") or container_data.get("Config", {}).get("Labels") or {}
        return labels.get("com.docker.compose.project") == self.allowed_project

    async def list_project_containers(self) -> list[dict[str, Any]]:
        async with aiodocker.Docker() as docker:
            containers = await docker.containers.list(all=True)
            result = []
            for container in containers:
                if not self._is_project_container(container._container):
                    continue
                result.append(
                    {
                        "id": container._id,
                        "name": container._container["Names"][0].lstrip("/"),
                        "state": container._container["State"],
                        "status": container._container["Status"],
                        "image": container._container["Image"],
                    }
                )
            logger.info(
                "container_list_fetched",
                container_count=len(result),
                compose_project=self.allowed_project,
            )
            return result

    async def get_container_logs(self, container_name: str, tail: int = 100) -> list[str]:
        async with aiodocker.Docker() as docker:
            try:
                container = await docker.containers.get(container_name)
                if not self._is_project_container(container._container):
                    logger.warning("container_logs_rejected_outside_project", container_name=container_name)
                    raise ForbiddenFromManagingThisContainerException()
                logs = await container.log(stdout=True, stderr=True, tail=tail)
                logger.info(
                    "container_logs_fetched",
                    container_name=container_name,
                    line_count=len(logs),
                )
                return logs
            except aiodocker.exceptions.DockerError as error:
                if error.status == 404:
                    logger.warning("container_logs_not_found", container_name=container_name)
                    raise ContainerNotFoundException(resource_name=container_name) from error
                logger.exception(
                    "container_logs_fetch_failed",
                    container_name=container_name,
                    error=str(error),
                )
                raise FailedToExecuteActionOnContainerException() from error

    async def get_container_stats(self, container_name: str) -> dict[str, float]:
        async with aiodocker.Docker() as docker:
            try:
                container = await docker.containers.get(container_name)
                if not self._is_project_container(container._container):
                    logger.warning("container_stats_rejected_outside_project", container_name=container_name)
                    raise ForbiddenFromManagingThisContainerException()

                stats = await container.stats(stream=False)
                stats_data = stats[0] if isinstance(stats, list) else stats

                mem_usage = stats_data.get("memory_stats", {}).get("usage", 0)
                mem_limit = stats_data.get("memory_stats", {}).get("limit", 0)
                mem_usage_mb = round(mem_usage / (1024 * 1024), 2)
                mem_limit_mb = round(mem_limit / (1024 * 1024), 2)
                mem_percent = round((mem_usage / mem_limit) * 100, 2) if mem_limit > 0 else 0.0

                cpu_stats = stats_data.get("cpu_stats", {})
                precpu_stats = stats_data.get("precpu_stats", {})
                cpu_delta = (
                    cpu_stats.get("cpu_usage", {}).get("total_usage", 0)
                    - precpu_stats.get("cpu_usage", {}).get("total_usage", 0)
                )
                system_delta = (
                    cpu_stats.get("system_cpu_usage", 0)
                    - precpu_stats.get("system_cpu_usage", 0)
                )
                cpu_percent = 0.0
                if system_delta > 0 and cpu_delta > 0:
                    percpu_usage = cpu_stats.get("cpu_usage", {}).get("percpu_usage", [])
                    online_cpus = len(percpu_usage) if percpu_usage else 1
                    cpu_percent = round((cpu_delta / system_delta) * online_cpus * 100.0, 2)

                logger.info(
                    "container_stats_fetched",
                    container_name=container_name,
                    cpu_percent=cpu_percent,
                    memory_usage_mb=mem_usage_mb,
                    memory_limit_mb=mem_limit_mb,
                    memory_percent=mem_percent,
                )
                return {
                    "memory_usage_mb": mem_usage_mb,
                    "memory_limit_mb": mem_limit_mb,
                    "memory_percent": mem_percent,
                    "cpu_percent": cpu_percent,
                }
            except aiodocker.exceptions.DockerError as error:
                if error.status == 404:
                    logger.warning("container_stats_not_found", container_name=container_name)
                    raise ContainerNotFoundException(resource_name=container_name) from error
                logger.exception(
                    "container_stats_fetch_failed",
                    container_name=container_name,
                    error=str(error),
                )
                raise FailedToGetContainersStatsException() from error


docker_manager = DockerManager()
