from decimal import Decimal

import pytest

from src.app.modules.finance.models.Wallet import Wallet


@pytest.mark.asyncio
async def test_payment_operation_approval_flow(
    requester_client,
    requester_user,
    authenticated_client,
    db_session,
    override_admin,
):
    assert override_admin.is_superuser

    worker_deposit = authenticated_client.post(
        "/payment-operations",
        headers={"Idempotency-Key": "worker-deposit-test-1"},
        json={"type": "DEPOSIT", "amount": "10.00"},
    )
    assert worker_deposit.status_code == 403

    deposit_response = requester_client.post(
        "/payment-operations",
        headers={"Idempotency-Key": "deposit-test-1"},
        json={"type": "DEPOSIT", "amount": "500.00"},
    )
    assert deposit_response.status_code == 201
    deposit_id = deposit_response.json()["id"]

    own_operations = requester_client.get("/payment-operations/mine")
    assert own_operations.status_code == 200
    assert [operation["id"] for operation in own_operations.json()] == [deposit_id]

    pending_operations = requester_client.get("/payment-operations/pending")
    assert pending_operations.status_code == 200
    assert pending_operations.json()[0]["username"] == requester_user.username

    completed_deposit = requester_client.post(
        f"/payment-operations/{deposit_id}/complete",
        json={"provider_reference": "manual-deposit-test-1"},
    )
    assert completed_deposit.status_code == 200
    assert completed_deposit.json()["status"] == "COMPLETED"

    withdrawal_response = requester_client.post(
        "/payment-operations",
        headers={"Idempotency-Key": "withdrawal-test-1"},
        json={"type": "WITHDRAWAL", "amount": "250.00"},
    )
    assert withdrawal_response.status_code == 201

    completed_withdrawal = requester_client.post(
        f"/payment-operations/{withdrawal_response.json()['id']}/complete",
        json={"provider_reference": "manual-withdrawal-test-1"},
    )
    assert completed_withdrawal.status_code == 200

    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    assert wallet.available_balance == Decimal("250.00")

    transactions = requester_client.get(f"/transactions/user/{requester_user.id}")
    assert transactions.status_code == 200
    assert [transaction["type"] for transaction in transactions.json()] == [
        "WITHDRAWAL",
        "DEPOSIT",
    ]
