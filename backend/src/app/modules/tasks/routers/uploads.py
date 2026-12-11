from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from src.app.deps.dbs import db_session
from src.app.deps.users import RequesterIntegrationUser
from src.app.modules.tasks.models.FileUpload import (
    FileUploadCreate,
    FileUploadRead,
    FileUploadResult,
    UploadPartUrlRequest,
    UploadPartUrlsRead,
)
from src.app.modules.tasks.services.file_upload_service import (
    abort_file_upload,
    complete_file_upload,
    create_part_urls,
    get_owned_upload_session,
    initiate_file_upload,
    read_upload_session,
)

router = APIRouter(prefix="/uploads", tags=["file uploads"])


@router.post("", response_model=FileUploadRead)
async def post_upload(
    session: db_session,
    user: RequesterIntegrationUser,
    request: FileUploadCreate,
):
    if user.auth_method == "api_key" and request.purpose != "task_resource":
        raise HTTPException(status_code=403, detail="API keys can only upload task resources")
    upload = await initiate_file_upload(session, user.user_id, request)
    uploaded_parts, file_id = await read_upload_session(session, upload)
    return FileUploadRead(
        id=upload.id,
        purpose=upload.purpose,
        task_id=upload.task_id,
        assignment_id=upload.assignment_id,
        question_key=upload.question_key,
        original_name=upload.original_name,
        content_type=upload.content_type,
        size_bytes=upload.size_bytes,
        part_size_bytes=upload.part_size_bytes,
        status=upload.status,
        expires_at=upload.expires_at,
        uploaded_parts=uploaded_parts,
        file_id=file_id,
    )


@router.get("/{upload_id}", response_model=FileUploadRead)
async def get_upload(
    session: db_session,
    user: RequesterIntegrationUser,
    upload_id: UUID,
):
    upload = await get_owned_upload_session(
        session, upload_id, user.user_id, task_resources_only=user.auth_method == "api_key"
    )
    uploaded_parts, file_id = await read_upload_session(session, upload)
    return FileUploadRead(
        id=upload.id,
        purpose=upload.purpose,
        task_id=upload.task_id,
        assignment_id=upload.assignment_id,
        question_key=upload.question_key,
        original_name=upload.original_name,
        content_type=upload.content_type,
        size_bytes=upload.size_bytes,
        part_size_bytes=upload.part_size_bytes,
        status=upload.status,
        expires_at=upload.expires_at,
        uploaded_parts=uploaded_parts,
        file_id=file_id,
    )


@router.post("/{upload_id}/part-urls", response_model=UploadPartUrlsRead)
async def post_part_urls(
    session: db_session,
    user: RequesterIntegrationUser,
    upload_id: UUID,
    request: UploadPartUrlRequest,
):
    upload = await get_owned_upload_session(
        session, upload_id, user.user_id, task_resources_only=user.auth_method == "api_key"
    )
    if upload.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload session is not active",
        )
    parts = await create_part_urls(upload, request.part_numbers)
    return UploadPartUrlsRead(parts=parts)


@router.post("/{upload_id}/complete", response_model=FileUploadResult)
async def post_complete_upload(
    session: db_session,
    user: RequesterIntegrationUser,
    upload_id: UUID,
):
    upload = await get_owned_upload_session(
        session, upload_id, user.user_id, task_resources_only=user.auth_method == "api_key"
    )
    return await complete_file_upload(session, upload)


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_upload(
    session: db_session,
    user: RequesterIntegrationUser,
    upload_id: UUID,
):
    upload = await get_owned_upload_session(
        session, upload_id, user.user_id, task_resources_only=user.auth_method == "api_key"
    )
    await abort_file_upload(session, upload)
