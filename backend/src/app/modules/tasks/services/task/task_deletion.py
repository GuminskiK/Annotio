from uuid import UUID

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.exceptions import (
    CampaignNotDraft,
    ConflictException,
    TaskNotFoundException,
)
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from backend.src.app.modules.tasks.services.upload.upload_cleanup import delete_upload_sessions
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
)
from src.app.modules.tasks.models.Tasks import (
    Task,
)

logger = get_logger(__name__)


async def delete_task_and_preserve_assignment_history(
    session: AsyncSession,
    task: Task,
) -> None:
    assignment_result = await session.exec(
        select(TaskAssignment).where(TaskAssignment.task_id == task.id)
    )
    assignments = list(assignment_result.all())
    if any(assignment.status in OPEN_ASSIGNMENT_STATUSES for assignment in assignments):
        raise ConflictException(
            "A task cannot be deleted while assignments are still open"
        )
    assignment_ids = [assignment.id for assignment in assignments]
    for assignment in assignments:
        if assignment.task_title is None:
            assignment.task_title = str(
                (task.data_json or {}).get("instruction") or "Task bez tytułu"
            )
        assignment.task_id = None
        assignment.result_data_json = None
        assignment.draft_data_json = None
        assignment.draft_updated_at = None
        session.add(assignment)

    if assignment_ids:
        response_files_result = await session.exec(
            select(AssignmentResponseFile).where(
                AssignmentResponseFile.assignment_id.in_(assignment_ids)
            )
        )
        for response_file in response_files_result.all():
            await object_storage.delete(response_file.storage_path)
            await session.delete(response_file)

    await delete_upload_sessions(session, [task.id], assignment_ids)

    resources_result = await session.exec(
        select(ResourceFile).where(ResourceFile.task_id == task.id)
    )
    for resource in resources_result.all():
        await delete_resource_file_preserving_shared_storage(session, resource)

    await session.delete(task)


async def delete_task(session: AsyncSession, task_id: UUID, owner_id: UUID):
    result = await session.exec(
        select(Task, Campaign.status)
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(
            Task.id == task_id,
            Task.owner_id == owner_id,
            Campaign.requester_id == owner_id,
        )
        .with_for_update()
    )
    task_row = result.one_or_none()
    if task_row is None:
        logger.warning(
            "task_delete_failed_not_found", task_id=str(task_id), owner_id=str(owner_id)
        )
        raise TaskNotFoundException()

    db_task, campaign_status = task_row
    if campaign_status != CampaignStatus.DRAFT:
        raise CampaignNotDraft()

    await delete_task_and_preserve_assignment_history(session, db_task)
    await session.commit()
    logger.info("task_deleted", task_id=str(task_id), owner_id=str(owner_id))


async def delete_resource_file_preserving_shared_storage(
    session: AsyncSession,
    resource: ResourceFile,
) -> None:
    storage_path = resource.storage_path
    await session.delete(resource)
    await session.flush()
    references_result = await session.exec(
        select(func.count())
        .select_from(ResourceFile)
        .where(ResourceFile.storage_path == storage_path)
    )
    if references_result.one() == 0:
        await object_storage.delete(storage_path)


async def deactivate_task(
    session: AsyncSession,
    task_id: UUID,
    owner_id: UUID,
) -> Task:
    result = await session.exec(
        select(Task, col(Campaign.status))
        .join(Campaign, col(Campaign.id) == col(Task.campaign_id))
        .where(
            Task.id == task_id,
            Task.owner_id == owner_id,
            Campaign.requester_id == owner_id,
        )
        .with_for_update()
    )
    task_row = result.one_or_none()
    if task_row is None:
        raise TaskNotFoundException()
    task, campaign_status = task_row
    if campaign_status != CampaignStatus.PAUSED:
        raise CampaignNotDraft()
    if not task.active:
        return task
    task.active = False
    session.add(task)
    pending_uploads_result = await session.exec(
        select(FileUploadSession).where(
            FileUploadSession.task_id == task.id,
            FileUploadSession.purpose == "task_resource",
            FileUploadSession.status == "pending",
        )
    )
    for upload in pending_uploads_result.all():
        await object_storage.abort_multipart_upload(
            upload.storage_path,
            upload.multipart_upload_id,
        )
        await session.delete(upload)
    await session.commit()
    await session.refresh(task)
    logger.info("task_deactivated", task_id=str(task_id), owner_id=str(owner_id))
    return task
