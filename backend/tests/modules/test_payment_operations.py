from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qsl
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlmodel import select

from src.app.core.config import settings
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
    PaymentOperationType,
)
from src.app.modules.finance.models.Transaction import Transaction
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.routers import stripe_connect
from src.app.modules.finance.services import (
    payment_operation_service,
    reconciliation_worker,
    stripe_connect_service,
)
from src.app.modules.finance.services.payment_operation_service import (
    create_checkout_for_payment_operation,
    create_payment_operation,
    handle_stripe_checkout_event,
    process_stripe_withdrawal,
)
from tests.conf_and_utils.sql_lite import TestingSessionLocal


@pytest.mark.asyncio
async def test_manual_mode_is_opt_in_limited_and_idempotent(
    requester_client, requester_user, authenticated_client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "STRIPE_CONNECT_ENABLED", False)
    monkeypatch.setattr(settings, "MANUAL_PAYMENT_TEST_MODE", False)
    monkeypatch.setattr(settings, "MAX_PAYMENT_OPERATION_AMOUNT", Decimal("200.00"))
    headers = {"Idempotency-Key": "manual-deposit"}
    payload = {"type": "DEPOSIT", "amount": "200.00"}
    assert requester_client.post("/payment-operations", headers=headers, json=payload).status_code == 503
    monkeypatch.setattr(settings, "MANUAL_PAYMENT_TEST_MODE", True)
    assert authenticated_client.post("/payment-operations", headers=headers, json=payload).status_code == 403
    first = requester_client.post("/payment-operations", headers=headers, json=payload)
    second = requester_client.post("/payment-operations", headers=headers, json=payload)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["status"] == "COMPLETED"
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("200.00")
    for kind in ("DEPOSIT", "WITHDRAWAL"):
        response = requester_client.post(
            "/payment-operations",
            headers={"Idempotency-Key": f"over-limit-{kind}"},
            json={"type": kind, "amount": "200.01"},
        )
        assert response.status_code == 400
    withdrawal = requester_client.post(
        "/payment-operations",
        headers={"Idempotency-Key": "manual-withdrawal"},
        json={"type": "WITHDRAWAL", "amount": "200.00"},
    )
    assert withdrawal.status_code == 201
    assert withdrawal.json()["status"] == "COMPLETED"
    await db_session.refresh(wallet)
    assert wallet.available_balance == wallet.locked_balance == Decimal("0.00")
    assert requester_client.post(
        f"/payment-operations/{first.json()['id']}/complete", json={}
    ).status_code == 404


@pytest.mark.asyncio
async def test_stripe_form_requests_use_async_encoded_body(monkeypatch):
    real_client = httpx.AsyncClient
    requests = []

    async def handler(request):
        requests.append(request)
        if request.url.path.endswith("/sessions"):
            return httpx.Response(200, json={"id": "cs_test_1", "url": "https://example.test"})
        return httpx.Response(200, json={"id": "tr_test_1"})

    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", SecretStr("sk_test_fake"))
    monkeypatch.setattr(
        stripe_connect_service.httpx, "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    operation_id = uuid4()
    await stripe_connect_service.create_checkout_session(operation_id, 1000, "checkout-key")
    await stripe_connect_service.create_connected_transfer(operation_id, "acct_test", 1000)
    assert len(requests) == 2
    checkout_form = parse_qsl(requests[0].content.decode())
    assert ("payment_method_types[]", "card") in checkout_form
    assert ("payment_method_types[]", "blik") in checkout_form
    assert requests[0].headers["content-type"] == "application/x-www-form-urlencoded"
    assert ("destination", "acct_test") in parse_qsl(requests[1].content.decode())


def checkout_for(operation, **overrides):
    return {
        "id": operation.provider_reference or "cs_test_recovered",
        "metadata": {"payment_operation_id": str(operation.id)},
        "amount_total": int(operation.amount * 100),
        "currency": "pln",
        "payment_status": "paid",
        **overrides,
    }


@pytest.mark.asyncio
async def test_webhook_retries_mismatches_and_credits_once(
    requester_client, requester_user, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "STRIPE_CONNECT_ENABLED", True)
    operation = PaymentOperation(
        user_id=requester_user.id,
        amount=Decimal("25.00"),
        type=PaymentOperationType.DEPOSIT,
        provider="stripe",
        provider_reference="cs_test_1",
    )
    db_session.add(operation)
    await db_session.commit()
    event = {"type": "checkout.session.completed", "data": {"object": checkout_for(operation, amount_total=1)}}
    monkeypatch.setattr(stripe_connect, "verify_webhook_event", lambda payload, signature: event)
    headers = {"stripe-signature": "test"}
    assert requester_client.post("/stripe/webhook", content=b"{}", headers=headers).status_code == 503
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    assert wallet.available_balance == Decimal("0.00")
    event["data"]["object"] = checkout_for(operation)
    assert requester_client.post("/stripe/webhook", content=b"{}", headers=headers).status_code == 200
    assert requester_client.post("/stripe/webhook", content=b"{}", headers=headers).status_code == 200
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("25.00")


@pytest.mark.asyncio
async def test_paid_webhook_recovers_failed_or_unrecorded_checkout(db_session, requester_user):
    operation = PaymentOperation(
        user_id=requester_user.id,
        amount=Decimal("25.00"),
        type=PaymentOperationType.DEPOSIT,
        provider="stripe",
        status=PaymentOperationStatus.FAILED,
    )
    db_session.add(operation)
    await db_session.commit()
    checkout = checkout_for(operation)
    assert await handle_stripe_checkout_event(db_session, "checkout.session.async_payment_succeeded", checkout)
    assert await handle_stripe_checkout_event(db_session, "checkout.session.completed", checkout)
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    assert wallet.available_balance == Decimal("25.00")
    assert operation.provider_reference == checkout["id"]


@pytest.mark.asyncio
async def test_reconciler_credits_paid_checkout_without_webhook(db_session, requester_user, monkeypatch):
    operation = PaymentOperation(
        user_id=requester_user.id,
        amount=Decimal("25.00"),
        type=PaymentOperationType.DEPOSIT,
        provider="stripe",
        provider_reference="cs_test_reconcile",
    )
    db_session.add(operation)
    await db_session.commit()
    checkout = checkout_for(operation)

    async def fetch_checkout(session_id):
        assert session_id == operation.provider_reference
        return checkout

    monkeypatch.setattr(reconciliation_worker.db_deps, "AsyncSessionLocal", TestingSessionLocal)
    monkeypatch.setattr(reconciliation_worker, "get_checkout_session", fetch_checkout)
    await reconciliation_worker.reconcile_payment_operation(operation.id)
    await reconciliation_worker.reconcile_payment_operation(operation.id)
    await db_session.refresh(operation)
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    await db_session.refresh(wallet)
    assert operation.status == PaymentOperationStatus.COMPLETED
    assert wallet.available_balance == Decimal("25.00")


@pytest.mark.asyncio
async def test_reconcile_existing_transfer_and_never_resend_old_uncertain_transfer(
    db_session, requester_user, monkeypatch
):
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("100.00")
    requester_user.stripe_account_id = "acct_test"
    await db_session.commit()
    operation = await create_payment_operation(
        db_session, requester_user.id, "WITHDRAWAL", Decimal("40.00"), "transfer-key", "stripe"
    )
    operation.created_at = datetime.now(timezone.utc) - timedelta(days=2)
    await db_session.commit()
    transfers = [{
        "id": "tr_test_existing",
        "amount": 4000,
        "currency": "pln",
        "destination": "acct_test",
        "metadata": {"payment_operation_id": str(operation.id)},
        "reversed": False,
        "amount_reversed": 0,
    }]

    async def list_transfers(operation_id):
        return transfers

    async def unexpected_transfer(*args):
        pytest.fail("A previously sent or old uncertain transfer must not be sent again")

    monkeypatch.setattr(payment_operation_service, "get_operation_transfers", list_transfers)
    monkeypatch.setattr(payment_operation_service, "create_connected_transfer", unexpected_transfer)
    result = await process_stripe_withdrawal(db_session, operation.id)
    assert result.status == PaymentOperationStatus.COMPLETED
    assert result.provider_reference == "tr_test_existing"
    assert (await process_stripe_withdrawal(db_session, operation.id)).id == operation.id
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("60.00")
    assert wallet.locked_balance == Decimal("0.00")
    transaction_count = len((await db_session.exec(select(Transaction))).all())
    assert transaction_count == 2

    second = await create_payment_operation(
        db_session, requester_user.id, "WITHDRAWAL", Decimal("10.00"), "old-transfer", "stripe"
    )
    second.created_at = datetime.now(timezone.utc) - timedelta(days=2)
    await db_session.commit()
    transfers.clear()
    with pytest.raises(HTTPException, match="manual reconciliation"):
        await process_stripe_withdrawal(db_session, second.id)


@pytest.mark.asyncio
async def test_old_checkout_without_reference_is_not_created_again(db_session, requester_user, monkeypatch):
    operation = PaymentOperation(
        user_id=requester_user.id,
        amount=Decimal("25.00"),
        type=PaymentOperationType.DEPOSIT,
        provider="stripe",
        created_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    db_session.add(operation)
    await db_session.commit()

    async def unexpected_checkout(*args, **kwargs):
        pytest.fail("An old uncertain checkout must not be created again")

    monkeypatch.setattr(payment_operation_service, "create_checkout_session", unexpected_checkout)
    with pytest.raises(HTTPException, match="manual reconciliation"):
        await create_checkout_for_payment_operation(db_session, operation.id, requester_user.id)


@pytest.mark.asyncio
async def test_retry_after_lost_stripe_transfer_response_settles_without_second_transfer(
    requester_client, requester_user, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "STRIPE_CONNECT_ENABLED", True)
    requester_user.stripe_account_id = "acct_test"
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("100.00")
    await db_session.commit()
    transfers = []

    async def list_transfers(operation_id):
        return transfers

    async def account_status(account_id):
        return {"payouts_enabled": True}

    async def transfer_then_lose_response(operation_id, account_id, amount):
        transfers.append({
            "id": "tr_test_sent",
            "amount": amount,
            "currency": "pln",
            "destination": account_id,
            "metadata": {"payment_operation_id": str(operation_id)},
            "reversed": False,
            "amount_reversed": 0,
        })
        raise HTTPException(status_code=502, detail="Simulated lost response")

    monkeypatch.setattr(payment_operation_service, "get_operation_transfers", list_transfers)
    monkeypatch.setattr(payment_operation_service, "get_connected_account_status", account_status)
    monkeypatch.setattr(payment_operation_service, "create_connected_transfer", transfer_then_lose_response)
    headers = {"Idempotency-Key": "lost-transfer-response"}
    payload = {"type": "WITHDRAWAL", "amount": "40.00"}
    assert requester_client.post("/payment-operations", headers=headers, json=payload).status_code == 502
    retry = requester_client.post("/payment-operations", headers=headers, json=payload)
    assert retry.status_code == 201
    assert retry.json()["status"] == "COMPLETED"
    assert len(transfers) == 1
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("60.00")
    assert wallet.locked_balance == Decimal("0.00")
