from decimal import Decimal
from uuid import UUID

import pytest
from sqlmodel import select

from src.app.core.config import settings
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.finance.models.Wallet import Wallet
from tests.conf_and_utils.variables_and_payloads import TEST_USER_EMAIL, campaign_payload, task_payload

@pytest.mark.asyncio
async def test_prepare(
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
        json=task_payload(campaign_id, reward="2.50", required_assignments=1)
    )
    assert task_response.status_code == 201

    activate_response = authenticated_client.patch(f"/campaigns/{campaign_id}/activate")
    assert activate_response.status_code == 200

    campaign = await db_session.get(Campaign, UUID(campaign_id))
    assert campaign is not None
    assert campaign.status == CampaignStatus.ACTIVE
    assert campaign.locked_budget == Decimal("2.50")

    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("7.50")
    assert wallet.locked_balance == Decimal("2.50")

