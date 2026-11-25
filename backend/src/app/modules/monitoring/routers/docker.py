from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from src.app.deps.users import AdminUser
from src.app.modules.monitoring.services.docker_manager import docker_manager

router = APIRouter(prefix="/containers", tags=["Container Management"])


@router.get("/")
async def get_containers_list(user: AdminUser):
    return await docker_manager.list_homeos_containers()

@router.get("/{container_name}/logs")
async def get_logs(container_name: str, user: AdminUser, tail: int = 50):
    return await docker_manager.get_container_logs(container_name, tail)

@router.get("/{container_name}/stats")
async def get_container_stats(container_name: str, user: AdminUser):
    return await docker_manager.get_container_stats(container_name)
