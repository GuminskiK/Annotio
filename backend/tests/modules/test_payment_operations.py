from decimal import Decimal

import pytest
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationType,
)
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.services.payment_operation_service import (
    approve_stripe_payment_operation,
    handle_stripe_checkout_event,
)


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
    assert deposit_response.json()["requires_admin_approval"] is True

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
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    assert wallet.available_balance == Decimal("250.00")
    assert wallet.locked_balance == Decimal("250.00")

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
        "LOCK_FUNDS",
        "DEPOSIT",
    ]


@pytest.mark.asyncio
async def test_stripe_checkout_webhook_credits_only_once(
    db_session,
    requester_user,
):
    operation = PaymentOperation(
        user_id=requester_user.id,
        amount=Decimal("25.00"),
        type=PaymentOperationType.DEPOSIT,
        provider="stripe",
        provider_reference="cs_test_wallet_deposit",
        requires_admin_approval=False,
    )
    db_session.add(operation)
    await db_session.commit()
    await db_session.refresh(operation)
    checkout = {
        "id": "cs_test_wallet_deposit",
        "metadata": {"payment_operation_id": str(operation.id)},
        "amount_total": 2500,
        "currency": "pln",
        "payment_status": "paid",
    }

    assert await handle_stripe_checkout_event(
        db_session,
        "checkout.session.completed",
        checkout,
    )
    assert await handle_stripe_checkout_event(
        db_session,
        "checkout.session.completed",
        checkout,
    )

    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    assert wallet.available_balance == Decimal("25.00")


@pytest.mark.asyncio
async def test_large_stripe_deposit_approval_allows_checkout_but_does_not_credit_wallet(
    db_session,
    requester_user,
):
    operation = PaymentOperation(
        user_id=requester_user.id,
        amount=Decimal("500.00"),
        type=PaymentOperationType.DEPOSIT,
        provider="stripe",
        requires_admin_approval=True,
    )
    db_session.add(operation)
    await db_session.commit()
    await db_session.refresh(operation)

    approved = await approve_stripe_payment_operation(db_session, operation.id)

    wallet = await db_session.get(Wallet, requester_user.id)
    assert approved.requires_admin_approval is False
    assert approved.status.value == "PENDING"
    assert wallet is not None
    assert wallet.available_balance == Decimal("0.00")


@pytest.mark.asyncio
async def test_rejected_withdrawal_releases_reserved_wallet_funds(
    requester_client,
    requester_user,
    db_session,
    override_admin,
):
    assert override_admin.is_superuser
    deposit = requester_client.post(
        "/payment-operations",
        headers={"Idempotency-Key": "release-test-deposit"},
        json={"type": "DEPOSIT", "amount": "100.00"},
    )
    assert deposit.status_code == 201
    completed_deposit = requester_client.post(
        f"/payment-operations/{deposit.json()['id']}/complete",
        json={"provider_reference": "release-test-deposit"},
    )
    assert completed_deposit.status_code == 200

    withdrawal = requester_client.post(
        "/payment-operations",
        headers={"Idempotency-Key": "release-test-withdrawal"},
        json={"type": "WITHDRAWAL", "amount": "40.00"},
    )
    assert withdrawal.status_code == 201
    rejected = requester_client.post(
        f"/payment-operations/{withdrawal.json()['id']}/reject",
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "FAILED"

    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    assert wallet.available_balance == Decimal("100.00")
    assert wallet.locked_balance == Decimal("0.00")
