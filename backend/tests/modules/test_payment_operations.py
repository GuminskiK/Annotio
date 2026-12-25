from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlmodel import select

from src.app.core.config import Settings, settings
from src.app.core.encryption import decode_key, encrypt_text
from src.app.core.system_account import SYSTEM_USER_ID
from src.app.modules.auth.models.Users import User
from src.app.modules.auth.services.users_service import remove_user
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationStatus,
    PaymentOperationType,
)
from src.app.modules.finance.models.Transaction import Transaction
from src.app.modules.finance.models.PendingStripeAccountClosure import PendingStripeAccountClosure
from src.app.modules.notifications.models.Notifications import Notification
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.routers import stripe_connect
from src.app.modules.finance.services import (
    payment_operation_service,
    reconciliation_worker,
    stripe_connect_service,
    stripe_closure_worker,
    stripe_payout_events,
)
from src.app.modules.finance.services.payment_operation_service import (
    create_checkout_for_payment_operation,
    create_payment_operation,
    handle_stripe_checkout_event,
    process_stripe_withdrawal,
)
from src.app.modules.finance.services.system_wallet import (
    get_system_wallet,
    transfer_wallet_to_system,
)
from tests.conf_and_utils.sql_lite import TestingSessionLocal


def _pending_stripe_closure():
    return PendingStripeAccountClosure(
        encrypted_account_id=encrypt_text(
            "acct_test123",
            decode_key(settings.EMAIL_ENCRYPTION_KEY),
            b"annotio:stripe-account-closure:v1",
        )
    )


def test_stripe_requires_connect_webhook_secret():
    with pytest.raises(ValueError, match="STRIPE_CONNECT_WEBHOOK_SECRET"):
        Settings(
            _env_file=None,
            ASSIGNMENT_ENCRYPTION_KEY=settings.ASSIGNMENT_ENCRYPTION_KEY,
            STRIPE_CONNECT_ENABLED=True,
            STRIPE_SECRET_KEY=SecretStr("sk_test_example"),
            STRIPE_WEBHOOK_SECRET=SecretStr("whsec_platform"),
            STRIPE_CONNECT_WEBHOOK_SECRET=SecretStr(""),
        )


@pytest.mark.asyncio
async def test_stripe_closure_retries_and_alerts_after_three_errors(db_session, user, monkeypatch):
    user.is_superuser = True
    item = _pending_stripe_closure()
    db_session.add_all([user, item])
    await db_session.commit()
    item_id = item.id

    async def failing_account(_account_id):
        raise stripe_connect_service.StripeAPIError("api_error")

    monkeypatch.setattr(stripe_closure_worker, "retrieve_connected_account", failing_account)
    now = datetime.now(timezone.utc)
    for attempt in range(3):
        assert not await stripe_closure_worker.process_stripe_closure(
            db_session, item_id, now + timedelta(hours=6 * attempt)
        )
    item = await db_session.get(PendingStripeAccountClosure, item_id)
    assert item.failure_count == 3 and item.error_alerted
    assert len((await db_session.exec(select(Notification))).all()) == 1
    assert not await stripe_closure_worker.process_stripe_closure(db_session, item_id, now + timedelta(hours=12, minutes=1))
    assert len((await db_session.exec(select(Notification))).all()) == 1


@pytest.mark.asyncio
async def test_stripe_closure_uses_configured_retry_and_alert_threshold(db_session, user, monkeypatch):
    user.is_superuser = True
    item = _pending_stripe_closure()
    db_session.add_all([user, item])
    await db_session.commit()
    item_id = item.id
    monkeypatch.setattr(settings, "STRIPE_CLOSURE_RETRY_HOURS", 2)
    monkeypatch.setattr(settings, "STRIPE_CLOSURE_FAILURE_ALERT_COUNT", 2)

    async def failing_account(_account_id):
        raise stripe_connect_service.StripeAPIError("api_error")

    monkeypatch.setattr(stripe_closure_worker, "retrieve_connected_account", failing_account)
    now = datetime.now(timezone.utc)
    await stripe_closure_worker.process_stripe_closure(db_session, item_id, now)
    assert item.failure_count == 1
    await stripe_closure_worker.process_stripe_closure(db_session, item_id, now + timedelta(hours=1))
    item = await db_session.get(PendingStripeAccountClosure, item_id)
    assert item.failure_count == 1
    await stripe_closure_worker.process_stripe_closure(db_session, item_id, now + timedelta(hours=2))
    assert item.failure_count == 2 and item.error_alerted
    notices = (await db_session.exec(select(Notification))).all()
    assert len(notices) == 1
    assert "at least 2 times" in notices[0].message


@pytest.mark.asyncio
async def test_stripe_closure_waits_for_payout_then_verifies_close(db_session, user, monkeypatch):
    user.is_superuser = True
    item = _pending_stripe_closure()
    db_session.add_all([user, item])
    await db_session.commit()
    item_id = item.id
    state = {"closed": False, "payout": "in_transit", "close_calls": 0}

    async def account(_account_id):
        return {"closed": state["closed"], "applied_configurations": ["recipient"]}

    async def payouts(_account_id):
        return [{"id": "po_test", "status": state["payout"]}]

    async def close(_account_id, configurations):
        assert configurations == ["recipient"]
        state["closed"] = True
        state["close_calls"] += 1
        return {}

    monkeypatch.setattr(stripe_closure_worker, "retrieve_connected_account", account)
    monkeypatch.setattr(stripe_closure_worker, "get_connected_account_payouts", payouts)
    monkeypatch.setattr(stripe_closure_worker, "close_connected_account", close)
    now = datetime.now(timezone.utc)
    assert not await stripe_closure_worker.process_stripe_closure(db_session, item_id, now)
    assert not await stripe_closure_worker.process_stripe_closure(db_session, item_id, now + timedelta(days=7))
    item = await db_session.get(PendingStripeAccountClosure, item_id)
    assert item.failure_count == 0 and item.waiting_alerted
    assert state["close_calls"] == 0
    assert len((await db_session.exec(select(Notification))).all()) == 1
    state["payout"] = "paid"
    assert await stripe_closure_worker.process_stripe_closure(db_session, item_id, now + timedelta(days=7, hours=6))
    assert await db_session.get(PendingStripeAccountClosure, item_id) is None
    assert state["close_calls"] == 1


@pytest.mark.asyncio
async def test_failed_stripe_payout_notifies_once(db_session, user, requester_user, monkeypatch):
    import stripe

    user.stripe_account_id = "acct_test123"
    requester_user.is_superuser = True
    db_session.add_all([user, requester_user])
    await db_session.commit()
    event = stripe.Event.construct_from({
        "id": "evt_test123",
        "account": "acct_test123",
        "data": {"object": {"id": "po_test", "status": "failed"}},
    }, "sk_test_dummy")
    monkeypatch.setattr(stripe.Webhook, "construct_event", lambda *_args: event)
    assert stripe_connect_service.verify_webhook_event(b"{}", "signature")["data"]["object"]["status"] == "failed"
    await stripe_payout_events.handle_failed_payout(db_session, event)
    await stripe_payout_events.handle_failed_payout(db_session, event)
    notices = (await db_session.exec(select(Notification))).all()
    assert {notice.recipient_user_id for notice in notices} == {user.id, requester_user.id}
    assert len(notices) == 2


@pytest.mark.asyncio
async def test_failed_payout_alerts_without_closing_account(db_session, user, monkeypatch):
    user.is_superuser = True
    item = _pending_stripe_closure()
    db_session.add_all([user, item])
    await db_session.commit()
    item_id = item.id

    async def account(_account_id):
        return {"closed": False, "applied_configurations": ["recipient"]}

    async def payouts(_account_id):
        return [{"id": "po_test", "status": "failed"}]

    async def close(_account_id, _configurations):
        pytest.fail("An account with a failed payout must not be closed")

    monkeypatch.setattr(stripe_closure_worker, "retrieve_connected_account", account)
    monkeypatch.setattr(stripe_closure_worker, "get_connected_account_payouts", payouts)
    monkeypatch.setattr(stripe_closure_worker, "close_connected_account", close)
    now = datetime.now(timezone.utc)
    assert not await stripe_closure_worker.process_stripe_closure(db_session, item_id, now)
    assert not await stripe_closure_worker.process_stripe_closure(db_session, item_id, now + timedelta(hours=6))
    item = await db_session.get(PendingStripeAccountClosure, item_id)
    assert item.last_error == "payout_failed" and item.failure_count == 0
    assert len((await db_session.exec(select(Notification))).all()) == 1


@pytest.mark.asyncio
async def test_stripe_balance_wait_is_not_counted_as_failure(db_session, user, monkeypatch):
    user.is_superuser = True
    item = _pending_stripe_closure()
    db_session.add_all([user, item])
    await db_session.commit()
    item_id = item.id

    async def account(_account_id):
        return {"closed": False, "applied_configurations": ["recipient"]}

    async def payouts(_account_id):
        return []

    async def close(_account_id, _configurations):
        raise stripe_connect_service.StripeAPIError("cannot_delete_account_with_balance")

    monkeypatch.setattr(stripe_closure_worker, "retrieve_connected_account", account)
    monkeypatch.setattr(stripe_closure_worker, "get_connected_account_payouts", payouts)
    monkeypatch.setattr(stripe_closure_worker, "close_connected_account", close)
    now = datetime.now(timezone.utc)
    for hours in (0, 6, 12):
        assert not await stripe_closure_worker.process_stripe_closure(db_session, item_id, now + timedelta(hours=hours))
    item = await db_session.get(PendingStripeAccountClosure, item_id)
    assert item.failure_count == 0 and item.last_error == "stripe_balance_or_pending_resources"
    assert not (await db_session.exec(select(Notification))).all()


@pytest.mark.asyncio
async def test_connected_payout_listing_paginates_with_account_header(monkeypatch):
    real_client = httpx.AsyncClient
    requests = []

    async def handler(request):
        requests.append(request)
        if "starting_after" not in request.url.params:
            return httpx.Response(200, json={"data": [{"id": "po_1", "status": "paid"}], "has_more": True})
        return httpx.Response(200, json={"data": [{"id": "po_2", "status": "pending"}], "has_more": False})

    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", SecretStr("sk_test_fake"))
    monkeypatch.setattr(
        stripe_connect_service.httpx, "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    payouts = await stripe_connect_service.get_connected_account_payouts("acct_test123")
    assert [payout["id"] for payout in payouts] == ["po_1", "po_2"]
    assert all(request.headers["Stripe-Account"] == "acct_test123" for request in requests)
    assert requests[1].url.params["starting_after"] == "po_1"


def test_stripe_closures_are_admin_only(authenticated_client):
    assert authenticated_client.get("/privacy/stripe-closures").status_code == 403


@pytest.mark.asyncio
async def test_connect_webhook_verifies_its_own_secret_and_notifies(
    client, db_session, user, requester_user, monkeypatch
):
    user.stripe_account_id = "acct_test123"
    requester_user.is_superuser = True
    db_session.add_all([user, requester_user])
    await db_session.commit()
    monkeypatch.setattr(settings, "STRIPE_CONNECT_ENABLED", True)
    monkeypatch.setattr(settings, "STRIPE_CONNECT_WEBHOOK_SECRET", SecretStr("whsec_connect_test"))
    event = {
        "id": "evt_test456", "object": "event", "type": "payout.failed",
        "account": "acct_test123",
        "data": {"object": {"id": "po_test", "object": "payout", "status": "failed"}},
    }
    payload = json.dumps(event).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(
        b"whsec_connect_test", timestamp.encode() + b"." + payload, hashlib.sha256
    ).hexdigest()
    headers = {"stripe-signature": f"t={timestamp},v1={signature}"}
    assert client.post("/stripe/connect-webhook", content=payload, headers={"stripe-signature": "bad"}).status_code == 400
    assert client.post("/stripe/connect-webhook", content=payload, headers=headers).status_code == 200
    assert client.post("/stripe/connect-webhook", content=payload, headers=headers).status_code == 200
    notices = (await db_session.exec(select(Notification))).all()
    assert {user.id, requester_user.id} <= {notice.recipient_user_id for notice in notices}
    assert len(notices) == len({notice.recipient_user_id for notice in notices})


@pytest.mark.asyncio
async def test_system_wallet_is_singleton_and_account_cannot_be_deleted(
    db_session, fake_redis
):
    wallet = await get_system_wallet(db_session)
    await db_session.commit()
    assert wallet.user_id == SYSTEM_USER_ID
    assert wallet.available_balance == Decimal("0")
    assert (await get_system_wallet(db_session)).user_id == wallet.user_id
    user = await db_session.get(User, SYSTEM_USER_ID)
    assert user is not None
    assert user.is_blocked and user.is_anonymized and not user.is_activated
    with pytest.raises(HTTPException) as error:
        await remove_user(fake_redis, db_session, SYSTEM_USER_ID)
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_system_wallet_transfer_preserves_balances_and_is_idempotent(db_session, user):
    wallet = await db_session.get(Wallet, user.id)
    wallet.available_balance = Decimal("12.50")
    wallet.locked_balance = Decimal("7.25")
    db_session.add(wallet)
    await db_session.commit()
    transfer = await transfer_wallet_to_system(db_session, user.id)
    await db_session.commit()
    system_wallet = await get_system_wallet(db_session)
    assert system_wallet.available_balance == Decimal("12.50")
    assert system_wallet.locked_balance == Decimal("7.25")
    assert wallet.available_balance == wallet.locked_balance == Decimal("0")
    assert (await transfer_wallet_to_system(db_session, user.id)).id == transfer.id
    assert system_wallet.available_balance == Decimal("12.50")
    assert system_wallet.locked_balance == Decimal("7.25")


def test_system_wallet_rejects_non_admins(authenticated_client):
    assert authenticated_client.get("/wallet/system").status_code == 403


def test_system_wallet_is_visible_to_admin(client, override_admin):
    response = client.get("/wallet/system")
    assert response.status_code == 200
    assert response.json()["user_id"] == str(SYSTEM_USER_ID)
    assert Decimal(response.json()["available_balance"]) == 0


def test_account_closure_requires_explicit_confirmation(authenticated_client):
    assert authenticated_client.delete("/users/me").status_code == 422
    assert authenticated_client.request(
        "DELETE", "/users/me", json={"confirm_forfeit": False}
    ).status_code == 403
    response = authenticated_client.request(
        "DELETE", "/users/me", json={"confirm_forfeit": True}
    )
    assert response.status_code == 200
    assert authenticated_client.get("/users/me").status_code == 401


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
async def test_connected_account_assigns_test_responsibilities_to_platform(monkeypatch):
    real_client = httpx.AsyncClient
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"id": "acct_test_1"})

    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", SecretStr("sk_test_fake"))
    monkeypatch.setattr(
        stripe_connect_service.httpx, "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    await stripe_connect_service.create_connected_account(uuid4(), "test@example.com", "test")
    body = json.loads(requests[0].content)
    assert body["defaults"]["responsibilities"] == {
        "fees_collector": "application",
        "losses_collector": "application",
    }


@pytest.mark.asyncio
async def test_onboarding_link_uses_supported_account_v2_fields(monkeypatch):
    real_client = httpx.AsyncClient
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"url": "https://example.test/onboarding"})

    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", SecretStr("sk_test_fake"))
    monkeypatch.setattr(
        stripe_connect_service.httpx, "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    await stripe_connect_service.create_onboarding_link("acct_test_1", "https://localhost")
    body = json.loads(requests[0].content)
    assert body["use_case"]["account_onboarding"] == {
        "refresh_url": "https://localhost/wallet?connect=refresh",
        "return_url": "https://localhost/wallet?connect=return",
    }


@pytest.mark.asyncio
async def test_connected_account_status_uses_v2_array_query_syntax(monkeypatch):
    real_client = httpx.AsyncClient
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"configuration": {}, "requirements": {}})

    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", SecretStr("sk_test_fake"))
    monkeypatch.setattr(
        stripe_connect_service.httpx, "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    await stripe_connect_service.get_connected_account_status("acct_test_1")
    assert list(requests[0].url.params.multi_items()) == [
        ("include[0]", "configuration.recipient"),
        ("include[1]", "requirements"),
    ]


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
    assert ("allowed_payment_method_types[]", "card") in checkout_form
    assert ("allowed_payment_method_types[]", "blik") in checkout_form
    assert not any(key == "payment_method_types[]" for key, _ in checkout_form)
    assert requests[0].headers["stripe-version"] == "2026-09-30.endive"
    assert requests[0].headers["content-type"] == "application/x-www-form-urlencoded"
    assert ("destination", "acct_test") in parse_qsl(requests[1].content.decode())


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_outcome", ["success", "unsupported", "other_error"])
async def test_checkout_recovers_legacy_idempotency_safely(monkeypatch, legacy_outcome):
    real_client = httpx.AsyncClient
    requests = []

    async def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(400, json={"error": {
                "type": "idempotency_error",
                "message": "Keys for idempotent requests can only be used with the same parameters",
            }})
        if len(requests) == 2 and legacy_outcome != "success":
            return httpx.Response(400, json={"error": {
                "type": "invalid_request_error",
                "param": "payment_method_types",
                "message": (
                    "payment_method_types is no longer supported"
                    if legacy_outcome == "unsupported" else "Other error"
                ),
            }})
        return httpx.Response(200, json={"id": "cs_test_1", "url": "https://example.test"})

    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", SecretStr("sk_test_fake"))
    monkeypatch.setattr(
        stripe_connect_service.httpx, "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    if legacy_outcome == "other_error":
        with pytest.raises(stripe_connect_service.StripeAPIError):
            await stripe_connect_service.create_checkout_session(uuid4(), 1000, "checkout-key")
    else:
        result = await stripe_connect_service.create_checkout_session(uuid4(), 1000, "checkout-key")
        assert result["id"] == "cs_test_1"

    assert requests[1].headers["idempotency-key"] == "checkout-key"
    assert "stripe-version" not in requests[1].headers
    assert ("payment_method_types[]", "card") in parse_qsl(requests[1].content.decode())
    if legacy_outcome == "unsupported":
        assert len(requests) == 3
        assert requests[2].headers["idempotency-key"] == "checkout-key-endive"
        assert requests[2].headers["stripe-version"] == "2026-09-30.endive"
    else:
        assert len(requests) == 2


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
async def test_insufficient_stripe_balance_releases_reservation_once(
    requester_client, requester_user, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "STRIPE_CONNECT_ENABLED", True)
    requester_user.stripe_account_id = "acct_test"
    wallet = await db_session.get(Wallet, requester_user.id)
    assert wallet is not None
    wallet.available_balance = Decimal("100.00")
    await db_session.commit()
    attempts = []

    async def list_transfers(operation_id):
        return []

    async def account_status(account_id):
        return {"payouts_enabled": True}

    async def insufficient_balance(operation_id, account_id, amount):
        attempts.append(operation_id)
        raise stripe_connect_service.StripeAPIError("balance_insufficient")

    monkeypatch.setattr(payment_operation_service, "get_operation_transfers", list_transfers)
    monkeypatch.setattr(payment_operation_service, "get_connected_account_status", account_status)
    monkeypatch.setattr(payment_operation_service, "create_connected_transfer", insufficient_balance)
    headers = {"Idempotency-Key": "insufficient-platform-balance"}
    payload = {"type": "WITHDRAWAL", "amount": "40.00"}

    first = requester_client.post("/payment-operations", headers=headers, json=payload)
    retry = requester_client.post("/payment-operations", headers=headers, json=payload)
    assert first.status_code == retry.status_code == 201
    assert first.json()["status"] == retry.json()["status"] == "FAILED"
    assert first.json()["id"] == retry.json()["id"]
    assert len(attempts) == 1
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("100.00")
    assert wallet.locked_balance == Decimal("0.00")
    transactions = (await db_session.exec(select(Transaction))).all()
    assert [transaction.type.value for transaction in transactions].count("RELEASE_FUNDS") == 1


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
