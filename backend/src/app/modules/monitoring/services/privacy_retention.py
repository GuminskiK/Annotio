from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import or_
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.config import settings
from src.app.core.logger import get_logger
from src.app.core.storage import object_storage
from src.app.modules.audit.models.Dispute import Dispute
from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.CampaignAuditor import CampaignAuditor
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.monitoring.models.AccessLog import AccessLog
from src.app.modules.monitoring.models.StorageCleanup import StorageCleanup
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from backend.src.app.modules.tasks.services.upload.upload_cleanup import delete_upload_sessions
from src.app.modules.tasks.models.ExportJob import ExportJob
from src.app.modules.tasks.models.ResourceFile import ResourceFile
from src.app.modules.tasks.models.TaskAssignments import (
    OPEN_ASSIGNMENT_STATUSES,
    TaskAssignment,
)
from src.app.modules.tasks.models.Tasks import Task

logger = get_logger(__name__)


async def purge_due_campaign_tasks(session: AsyncSession, now: datetime) -> int:
    cutoff = now - timedelta(days=settings.TASK_RETENTION_DAYS)
    campaigns_result = await session.exec(
        select(Campaign)
        .where(
            Campaign.status == CampaignStatus.FINISHED,
            col(Campaign.completed_at) <= cutoff,
        )
        .with_for_update(skip_locked=True)
    )
    purged_task_count = 0
    for campaign in campaigns_result.all():
        task_result = await session.exec(
            select(Task).where(Task.campaign_id == campaign.id).with_for_update()
        )
        tasks = list(task_result.all())
        task_ids = [task.id for task in tasks]
        jobs_result = await session.exec(
            select(ExportJob)
            .where(
                or_(
                    col(ExportJob.campaign_id) == campaign.id,
                    col(ExportJob.task_id).in_(task_ids),
                )
            )
            .with_for_update()
        )
        jobs = list(jobs_result.all())
        if any(job.status == "PROCESSING" for job in jobs):
            logger.info(
                "campaign_retention_waiting_for_export", campaign_id=str(campaign.id)
            )
            continue
        assignments: list[TaskAssignment] = []
        if task_ids:
            assignments_result = await session.exec(
                select(TaskAssignment).where(col(TaskAssignment.task_id).in_(task_ids))
            )
            assignments = list(assignments_result.all())
        if any(
            assignment.status in OPEN_ASSIGNMENT_STATUSES for assignment in assignments
        ):
            logger.warning(
                "campaign_retention_skipped_open_assignments",
                campaign_id=str(campaign.id),
            )
            continue
        for job in jobs:
            if (
                job.storage_path
                and await session.get(StorageCleanup, job.storage_path) is None
            ):
                session.add(StorageCleanup(storage_path=job.storage_path))
            await session.delete(job)

        assignment_ids = [assignment.id for assignment in assignments]
        worker_ids = {
            assignment.worker_id
            for assignment in assignments
            if assignment.worker_id is not None
        }
        worker_history_ids: dict[UUID, UUID] = {}
        if worker_ids:
            worker_history_result = await session.exec(
                select(User.id, User.history_id).where(col(User.id).in_(worker_ids))
            )
            worker_history_ids = dict(worker_history_result.all())
        related_file_ids = []
        resource_result = (
            await session.exec(
                select(ResourceFile).where(col(ResourceFile.task_id).in_(task_ids))
            )
            if task_ids
            else None
        )
        resources = list(resource_result.all()) if resource_result is not None else []
        response_files: list[AssignmentResponseFile] = []
        if assignment_ids:
            response_files_result = await session.exec(
                select(AssignmentResponseFile).where(
                    col(AssignmentResponseFile.assignment_id).in_(assignment_ids)
                )
            )
            response_files = list(response_files_result.all())
        related_file_ids.extend(resource.id for resource in resources)
        related_file_ids.extend(response_file.id for response_file in response_files)
        if related_file_ids:
            access_logs_result = await session.exec(
                select(AccessLog).where(col(AccessLog.file_id).in_(related_file_ids))
            )
            for access_log in access_logs_result.all():
                await session.delete(access_log)

        await delete_upload_sessions(session, task_ids, assignment_ids)

        for response_file in response_files:
            if await session.get(StorageCleanup, response_file.storage_path) is None:
                session.add(StorageCleanup(storage_path=response_file.storage_path))
            await session.delete(response_file)

        for resource in resources:
            storage_path = resource.storage_path
            await session.delete(resource)
            await session.flush()
            references = await session.exec(
                select(func.count())
                .select_from(ResourceFile)
                .where(ResourceFile.storage_path == storage_path)
            )
            if (
                references.one() == 0
                and await session.get(StorageCleanup, storage_path) is None
            ):
                session.add(StorageCleanup(storage_path=storage_path))

        for assignment in assignments:
            if (
                assignment.worker_history_id is None
                and assignment.worker_id is not None
            ):
                assignment.worker_history_id = worker_history_ids[assignment.worker_id]
            assignment.worker_id = None
            assignment.task_id = None
            assignment.task_title = "Task removed"
            assignment.result_data_json = None
            assignment.draft_data_json = None
            assignment.draft_updated_at = None
            session.add(assignment)

            dispute_result = await session.exec(
                select(Dispute).where(Dispute.assignment_id == assignment.id)
            )
            dispute = dispute_result.one_or_none()
            if dispute is not None:
                await session.delete(dispute)

        auditor_result = await session.exec(
            select(CampaignAuditor).where(CampaignAuditor.campaign_id == campaign.id)
        )
        for auditor_assignment in auditor_result.all():
            await session.delete(auditor_assignment)

        for task in tasks:
            await session.delete(task)
            purged_task_count += 1
        await session.flush()
        await session.delete(campaign)
        await session.commit()

    await cleanup_storage_outbox(session, now)
    return purged_task_count


async def cleanup_storage_outbox(session: AsyncSession, now: datetime) -> int:
    result = await session.exec(select(StorageCleanup.storage_path))
    paths = list(result.all())
    deleted = 0
    failed = 0
    for path in paths:
        result = await session.exec(
            select(StorageCleanup)
            .where(StorageCleanup.storage_path == path)
            .with_for_update(skip_locked=True)
        )
        item = result.one_or_none()
        if item is None:
            await session.rollback()
            continue
        references = await session.exec(
            select(ResourceFile.id).where(ResourceFile.storage_path == path).limit(1)
        )
        if references.first() is not None:
            await session.delete(item)
            await session.commit()
            continue
        try:
            await object_storage.delete(item.storage_path)
        except Exception:
            logger.exception("retention_storage_cleanup_failed", storage_path=path)
            await session.rollback()
            failed += 1
            continue
        await session.delete(item)
        await session.commit()
        deleted += 1
    if failed:
        raise RuntimeError(f"{failed} retained storage objects could not be deleted")
    return deleted
