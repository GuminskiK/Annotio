from decimal import Decimal
from uuid import UUID

import pytest
from sqlmodel import select

from src.app.core.config import settings
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.finance.models.Wallet import Wallet
from tests.conf_and_utils.variables_and_payloads import TEST_USER_EMAIL, campaign_payload, task_payload


@pytest.mark.asyncio
async def test_create_tasks_and_activate_campaign(
    authenticated_client,
    user,
    db_session,
):
    wallet = await db_session.get(Wallet, user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("10.00")
    db_session.add(wallet)
    await db_session.commit()

    campaign_response = authenticated_client.post("/campaigns", json=campaign_payload())
    assert campaign_response.status_code == 201
    campaign_id = campaign_response.json()["id"]

    task_response = authenticated_client.post(
        "/tasks",
        json=task_payload(campaign_id, reward="2.50"),
    )
    assert task_response.status_code == 201

    activate_response = authenticated_client.patch(f"/campaigns/{campaign_id}/activate")
    assert activate_response.status_code == 200

    campaign = await db_session.get(Campaign, UUID(campaign_id))
    assert campaign is not None
    assert campaign.status == CampaignStatus.ACTIVE
    assert campaign.locked_budget == Decimal("5.00")

    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("5.00")
    assert wallet.locked_balance == Decimal("5.00")


@pytest.mark.asyncio
async def test_task_rejects_negative_reward(authenticated_client, user):
    campaign_response = authenticated_client.post("/campaigns", json=campaign_payload())
    assert campaign_response.status_code == 201

    response = authenticated_client.post(
        "/tasks",
        json=task_payload(campaign_response.json()["id"], reward="-1.00"),
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_task_rejects_too_short_time_limit(authenticated_client):
    campaign_response = authenticated_client.post("/campaigns", json=campaign_payload())
    assert campaign_response.status_code == 201

    response = authenticated_client.post(
        "/tasks",
        json=task_payload(
            campaign_response.json()["id"],
            time_limit_minutes=settings.MIN_TASK_TIME_LIMIT_MINUTES - 1,
        ),
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_active_campaign_cannot_be_modified(
    authenticated_client,
    user,
    db_session,
):
    wallet = await db_session.get(Wallet, user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("10.00")
    db_session.add(wallet)
    await db_session.commit()

    campaign_response = authenticated_client.post("/campaigns", json=campaign_payload())
    campaign_id = campaign_response.json()["id"]
    task_response = authenticated_client.post("/tasks", json=task_payload(campaign_id))
    assert task_response.status_code == 201
    assert authenticated_client.patch(f"/campaigns/{campaign_id}/activate").status_code == 200

    response = authenticated_client.patch(
        f"/campaigns/{campaign_id}",
        json={"title": "Should not change"},
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_campaign_activation_requires_available_funds(
    authenticated_client,
    user,
):
    campaign_response = authenticated_client.post("/campaigns", json=campaign_payload())
    campaign_id = campaign_response.json()["id"]
    task_response = authenticated_client.post("/tasks", json=task_payload(campaign_id))
    assert task_response.status_code == 201

    response = authenticated_client.patch(f"/campaigns/{campaign_id}/activate")

    assert response.status_code == 400
    assert response.json()["detail"] == "Insufficient available balance"
