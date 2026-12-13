from uuid import UUID

from fastapi import APIRouter
from src.app.core.exceptions import ForbiddenException
from src.app.deps.dbs import db_session
from src.app.deps.users import (
    RequesterIntegrationUser,
    RequesterUser,
    WorkerUser,
)
from src.app.modules.campaigns.models.CampaignAuditor import (
    CampaignAuditorInvite,
    CampaignAuditorRead,
)
from src.app.modules.campaigns.models.Campaigns import (
    CampaignAcceptancePolicyConfig,
    CampaignCreate,
    CampaignRead,
    CampaignUpdate,
    WorkerCampaignView,
)
from src.app.modules.campaigns.services.campaign_service import (
    activate_campaign,
    add_campaign_auditor,
    create_campaign,
    delete_campaign,
    end_campaign,
    fetch_campaign_acceptance_policy_config,
    fetch_campaign_auditors,
    fetch_campaign_by_id,
    fetch_user_campaigns,
    fetch_worker_campaign_view,
    pause_campaign,
    remove_campaign_auditor,
    resume_campaign,
    update_campaign,
)

router = APIRouter(prefix="/campaigns", tags=["campaigns"])

@router.get("/{campaign_id}/auditors", response_model=list[CampaignAuditorRead])
async def get_campaign_auditors(
    session: db_session,
    user: RequesterUser,
    campaign_id: UUID,
):
    return await fetch_campaign_auditors(session, campaign_id, user.user_id)


@router.post(
    "/{campaign_id}/auditors",
    response_model=CampaignAuditorRead,
    status_code=201,
)
async def post_campaign_auditor(
    session: db_session,
    user: RequesterUser,
    campaign_id: UUID,
    invite: CampaignAuditorInvite,
):
    return await add_campaign_auditor(
        session,
        campaign_id,
        user.user_id,
        invite.username,
    )


@router.delete("/{campaign_id}/auditors/{auditor_id}", status_code=204)
async def delete_campaign_auditor(
    session: db_session,
    user: RequesterUser,
    campaign_id: UUID,
    auditor_id: UUID,
):
    await remove_campaign_auditor(session, campaign_id, user.user_id, auditor_id)

@router.post("", response_model=CampaignRead, status_code=201)
async def post_campaign(session: db_session, user: RequesterIntegrationUser, campaign: CampaignCreate):
    return await create_campaign(session, campaign, user.user_id)

@router.get("/users/{user_id}", response_model=list[CampaignRead])
async def get_campaigns(session: db_session, user: RequesterUser, user_id: UUID):
    if user.user_id != user_id and not user.is_superuser:
        raise ForbiddenException("You can only view your own campaigns")
    return await fetch_user_campaigns(session, user_id)

@router.get("/mine", response_model=list[CampaignRead])
async def get_my_campaigns(session: db_session, user: RequesterUser):
    return await fetch_user_campaigns(session, user.user_id)

@router.get("/{campaign_id}/worker-view", response_model=WorkerCampaignView)
async def get_worker_campaign_view(
    session: db_session,
    campaign_id: UUID,
    user: WorkerUser,
):
    return await fetch_worker_campaign_view(session, campaign_id)

@router.get(
    "/policy-config",
    response_model=CampaignAcceptancePolicyConfig,
)
async def get_campaign_policy_config(user: RequesterUser):
    return fetch_campaign_acceptance_policy_config()

@router.get("/{campaign_id}", response_model=CampaignRead)
async def get_campaign(session: db_session, user: RequesterUser, campaign_id: UUID):
    return await fetch_campaign_by_id(
        session,
        campaign_id,
        user.user_id,
        user.is_superuser,
    )

@router.patch("/{campaign_id}", response_model=CampaignRead)
async def patch_campaign(session: db_session, user: RequesterUser, campaign_id: UUID, update: CampaignUpdate):
    return await update_campaign(session, update, campaign_id, user.user_id)

@router.delete("/{campaign_id}", status_code=204)
async def remove_campaign(session: db_session, user: RequesterUser, campaign_id: UUID):
    return await delete_campaign(session, campaign_id, user.user_id)

@router.patch("/{campaign_id}/activate", response_model=CampaignRead)
async def activate_campaign_route(session: db_session, user: RequesterUser, campaign_id: UUID):

    return await activate_campaign(session, campaign_id, user.user_id)


@router.patch("/{campaign_id}/pause", response_model=CampaignRead)
async def pause_campaign_route(
    session: db_session,
    user: RequesterUser,
    campaign_id: UUID,
):
    return await pause_campaign(session, campaign_id, user.user_id)


@router.patch("/{campaign_id}/resume", response_model=CampaignRead)
async def resume_campaign_route(
    session: db_session,
    user: RequesterUser,
    campaign_id: UUID,
):
    return await resume_campaign(session, campaign_id, user.user_id)


@router.patch("/{campaign_id}/end", response_model=CampaignRead)
async def end_campaign_route(
    session: db_session,
    user: RequesterUser,
    campaign_id: UUID,
):
    return await end_campaign(session, campaign_id, user.user_id)