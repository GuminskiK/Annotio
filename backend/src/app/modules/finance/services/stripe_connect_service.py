from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
import stripe
from fastapi import HTTPException

from src.app.core.config import settings
from src.app.core.logger import get_logger

logger = get_logger(__name__)
STRIPE_API_URL = "https://api.stripe.com"


class StripeAPIError(HTTPException):
    def __init__(
        self,
        code: str | None,
        *,
        error_type: str | None = None,
        parameter: str | None = None,
        message: str | None = None,
    ):
        super().__init__(status_code=502, detail="The payment provider could not process the request.")
        self.stripe_code = code
        self.stripe_type = error_type
        self.stripe_parameter = parameter
        self.stripe_message = message


async def _stripe_request(
    method: str,
    path: str,
    *,
    payload: dict[str, Any] | None = None,
    form_data: list[tuple[str, str]] | None = None,
    query: list[tuple[str, str]] | None = None,
    idempotency_key: str | None = None,
    api_version: str | None = None,
    connected_account: str | None = None,
) -> dict[str, Any]:
    secret_key = settings.STRIPE_SECRET_KEY.get_secret_value()
    headers = {"Authorization": f"Bearer {secret_key}"}
    if api_version:
        headers["Stripe-Version"] = api_version
    if connected_account:
        headers["Stripe-Account"] = connected_account
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    content = None
    if form_data is not None:
        content = urlencode(form_data)
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    try:
        async with httpx.AsyncClient(timeout=settings.STRIPE_REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.request(
                method,
                f"{STRIPE_API_URL}{path}",
                headers=headers,
                json=payload,
                content=content,
                params=urlencode(query) if query is not None else None,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as error:
        stripe_error: dict[str, Any] = {}
        try:
            stripe_error = error.response.json().get("error", {})
        except ValueError:
            pass
        logger.error(
            "stripe_api_request_failed",
            path=path,
            status_code=error.response.status_code,
            error_code=stripe_error.get("code"),
            error_type=stripe_error.get("type"),
        )
        code = stripe_error.get("code")
        error_type = stripe_error.get("type")
        parameter = stripe_error.get("param")
        message = stripe_error.get("message")
        raise StripeAPIError(
            code if isinstance(code, str) else None,
            error_type=error_type if isinstance(error_type, str) else None,
            parameter=parameter if isinstance(parameter, str) else None,
            message=message if isinstance(message, str) else None,
        ) from error
    except httpx.RequestError as error:
        logger.error("stripe_api_unavailable", path=path, error_type=type(error).__name__)
        raise HTTPException(
            status_code=502,
            detail="The payment provider is temporarily unavailable.",
        ) from error

    return response.json()


async def retrieve_connected_account(account_id: str) -> dict[str, Any]:
    return await _stripe_request("GET", f"/v2/core/accounts/{account_id}", api_version=settings.STRIPE_API_VERSION)


async def close_connected_account(account_id: str, configurations: list[str]) -> dict[str, Any]:
    return await _stripe_request(
        "POST",
        f"/v2/core/accounts/{account_id}/close",
        payload={"applied_configurations": configurations},
        api_version=settings.STRIPE_API_VERSION,
    )


async def get_connected_account_payouts(account_id: str) -> list[dict[str, Any]]:
    payouts: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(100):
        query = [("limit", "100")]
        if cursor:
            query.append(("starting_after", cursor))
        page = await _stripe_request("GET", "/v1/payouts", query=query, connected_account=account_id)
        data = page.get("data")
        has_more = page.get("has_more")
        if not isinstance(data, list) or not isinstance(has_more, bool) or any(
            not isinstance(item, dict) or not isinstance(item.get("id"), str)
            or item.get("status") not in {"pending", "in_transit", "paid", "failed", "canceled"}
            for item in data
        ):
            raise ValueError("Invalid Stripe payout list")
        payouts.extend(data)
        if not has_more:
            return payouts
        if not data or data[-1]["id"] == cursor:
            raise ValueError("Invalid Stripe payout pagination")
        cursor = data[-1]["id"]
    raise ValueError("Stripe payout list exceeds the safety limit")


async def create_connected_account(
    user_id: UUID,
    email: str,
    display_name: str,
) -> str:
    response = await _stripe_request(
        "POST",
        "/v2/core/accounts",
        payload={
            "contact_email": email,
            "display_name": display_name,
            "identity": {"country": "pl", "entity_type": "individual"},
            "configuration": {
                "recipient": {
                    "capabilities": {
                        "stripe_balance": {"stripe_transfers": {"requested": True}}
                    }
                }
            },
            "defaults": {
                "currency": "pln",
                "responsibilities": {
                    "fees_collector": "application",
                    "losses_collector": "application",
                },
            },
            "dashboard": "none",
            "include": ["configuration.recipient", "requirements"],
        },
        idempotency_key=f"annotio-connect-account-{user_id}",
        api_version=settings.STRIPE_API_VERSION,
    )
    account_id = response.get("id")
    if not isinstance(account_id, str) or not account_id.startswith("acct_"):
        logger.error("stripe_connect_account_response_invalid", user_id=str(user_id))
        raise HTTPException(status_code=502, detail="Could not create a payout account.")
    return account_id


async def create_onboarding_link(account_id: str, frontend_url: str) -> str:
    base_url = frontend_url.rstrip("/")
    response = await _stripe_request(
        "POST",
        "/v2/core/account_links",
        payload={
            "account": account_id,
            "use_case": {
                "type": "account_onboarding",
                "account_onboarding": {
                    "refresh_url": f"{base_url}/wallet?connect=refresh",
                    "return_url": f"{base_url}/wallet?connect=return",
                },
            },
        },
        api_version=settings.STRIPE_API_VERSION,
    )
    url = response.get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        logger.error("stripe_connect_account_link_invalid", account_id=account_id)
        raise HTTPException(status_code=502, detail="Could not start payout account setup.")
    return url


async def get_connected_account_status(account_id: str) -> dict[str, Any]:
    response = await _stripe_request(
        "GET",
        f"/v2/core/accounts/{account_id}",
        query=[
            ("include[0]", "configuration.recipient"),
            ("include[1]", "requirements"),
        ],
        api_version=settings.STRIPE_API_VERSION,
    )
    recipient = (response.get("configuration") or {}).get("recipient") or {}
    stripe_balance = (recipient.get("capabilities") or {}).get("stripe_balance") or {}
    transfers = stripe_balance.get("stripe_transfers") or {}
    requirements = response.get("requirements") or {}
    return {
        "connected": True,
        "payouts_enabled": transfers.get("status") == "active",
        "currently_due": requirements.get("currently_due") or [],
    }


async def create_checkout_session(
    operation_id: UUID,
    amount_minor: int,
    idempotency_key: str,
) -> dict[str, str]:
    frontend_url = settings.FRONTEND_URL.rstrip("/")
    form_data = [
        ("mode", "payment"),
        ("allowed_payment_method_types[]", "card"),
        ("allowed_payment_method_types[]", "blik"),
        ("line_items[0][price_data][currency]", "pln"),
        ("line_items[0][price_data][unit_amount]", str(amount_minor)),
        ("line_items[0][price_data][product_data][name]", "Annotio wallet deposit"),
        ("line_items[0][quantity]", "1"),
        (
            "success_url",
            f"{frontend_url}/wallet?payment=success&session_id={{CHECKOUT_SESSION_ID}}",
        ),
        ("cancel_url", f"{frontend_url}/wallet?payment=cancelled"),
        ("metadata[payment_operation_id]", str(operation_id)),
    ]
    try:
        response = await _stripe_request(
            "POST",
            "/v1/checkout/sessions",
            form_data=form_data,
            idempotency_key=idempotency_key,
            api_version="2026-09-30.endive",
        )
    except StripeAPIError as error:
        if (
            error.stripe_type != "idempotency_error"
            or "Keys for idempotent requests can only be used with the same parameters"
            not in (error.stripe_message or "")
        ):
            raise
        legacy_form = [
            ("payment_method_types[]" if key == "allowed_payment_method_types[]" else key, value)
            for key, value in form_data
        ]
        try:
            response = await _stripe_request(
                "POST",
                "/v1/checkout/sessions",
                form_data=legacy_form,
                idempotency_key=idempotency_key,
            )
        except StripeAPIError as legacy_error:
            if (
                legacy_error.stripe_type != "invalid_request_error"
                or legacy_error.stripe_parameter != "payment_method_types"
                or "no longer supported" not in (legacy_error.stripe_message or "")
            ):
                raise
            response = await _stripe_request(
                "POST",
                "/v1/checkout/sessions",
                form_data=form_data,
                idempotency_key=f"{idempotency_key}-endive",
                api_version="2026-09-30.endive",
            )
    session_id = response.get("id")
    checkout_url = response.get("url")
    if not isinstance(session_id, str) or not isinstance(checkout_url, str):
        logger.error("stripe_checkout_session_response_invalid", operation_id=str(operation_id))
        raise HTTPException(status_code=502, detail="Could not start the deposit payment.")
    return {"id": session_id, "url": checkout_url}


async def get_checkout_session(session_id: str) -> dict[str, Any]:
    return await _stripe_request("GET", f"/v1/checkout/sessions/{session_id}")


async def get_operation_transfers(operation_id: UUID) -> list[dict[str, Any]]:
    response = await _stripe_request(
        "GET",
        "/v1/transfers",
        query=[
            ("transfer_group", f"annotio-payment-operation-{operation_id}"),
            ("limit", "100"),
        ],
    )
    transfers = response.get("data")
    if not isinstance(transfers, list) or response.get("has_more"):
        logger.error("stripe_transfer_list_invalid", operation_id=str(operation_id))
        raise HTTPException(status_code=502, detail="Could not reconcile the payout.")
    if any(not isinstance(transfer, dict) for transfer in transfers):
        logger.error("stripe_transfer_list_invalid", operation_id=str(operation_id))
        raise HTTPException(status_code=502, detail="Could not reconcile the payout.")
    return transfers


async def create_connected_transfer(
    operation_id: UUID,
    account_id: str,
    amount_minor: int,
) -> str:
    response = await _stripe_request(
        "POST",
        "/v1/transfers",
        form_data=[
            ("amount", str(amount_minor)),
            ("currency", "pln"),
            ("destination", account_id),
            ("transfer_group", f"annotio-payment-operation-{operation_id}"),
            ("metadata[payment_operation_id]", str(operation_id)),
        ],
        idempotency_key=f"annotio-payout-{operation_id}",
    )
    transfer_id = response.get("id")
    if not isinstance(transfer_id, str) or not transfer_id.startswith("tr_"):
        logger.error("stripe_transfer_response_invalid", operation_id=str(operation_id))
        raise HTTPException(status_code=502, detail="Could not transfer funds to the payout account.")
    return transfer_id


def verify_webhook_event(payload: bytes, signature: str) -> dict[str, Any]:
    return stripe.Webhook.construct_event(
        payload,
        signature,
        settings.STRIPE_WEBHOOK_SECRET.get_secret_value(),
    ).to_dict()


def verify_connect_webhook_event(payload: bytes, signature: str) -> dict[str, Any]:
    secret = settings.STRIPE_CONNECT_WEBHOOK_SECRET.get_secret_value()
    if not secret:
        raise HTTPException(status_code=503, detail="Stripe Connect webhook is not configured.")
    return stripe.Webhook.construct_event(payload, signature, secret).to_dict()
