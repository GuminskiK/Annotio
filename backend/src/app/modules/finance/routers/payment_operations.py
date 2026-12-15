from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from sqlmodel import col, select

from src.app.core.config import settings
from src.app.core.exceptions import (
    BadRequestException,
    ForbiddenException,
    ResourceNotFoundException,
)
from src.app.deps.dbs import db_session
from src.app.deps.users import CurrentUser, WorkerUser
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationCreate,
    PaymentOperationRead,
)
from src.app.modules.finance.services.payment_operation_service import (
    complete_payment_operation,
    create_checkout_for_payment_operation,
    create_payment_operation,
    process_stripe_withdrawal,
)

router = APIRouter(prefix="/payment-operations", tags=["payment-operations"])

@router.get("/mine", response_model=list[PaymentOperationRead])
async def get_my_payment_operations(session: db_session, user: CurrentUser):
    result = await session.exec(
        select(PaymentOperation)
        .where(PaymentOperation.user_id == user.user_id)
        .order_by(col(PaymentOperation.created_at).desc())
    )
    return result.all()


@router.post("", response_model=PaymentOperationRead, status_code=201)
async def post_payment_operation(
    payload: PaymentOperationCreate,
    session: db_session,
    user: CurrentUser,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
):
    if (
        payload.type.value == "DEPOSIT"
        and Role.REQUESTER not in user.roles
        and not user.is_superuser
    ):
        raise ForbiddenException("The requester role is required to deposit funds")
    if (
        payload.type.value == "WITHDRAWAL"
        and Role.WORKER not in user.roles
        and not user.is_superuser
    ):
        raise ForbiddenException("The worker role is required to withdraw funds")

    if not settings.STRIPE_CONNECT_ENABLED and not settings.MANUAL_PAYMENT_TEST_MODE:
        raise HTTPException(status_code=503, detail="Payments are not configured")
    provider = "stripe" if settings.STRIPE_CONNECT_ENABLED else "manual"
    if (
        settings.STRIPE_CONNECT_ENABLED
        and payload.type.value == "WITHDRAWAL"
    ):
        account_owner = await session.get(User, user.user_id)
        if account_owner is None or not account_owner.stripe_account_id:
            raise BadRequestException("Connect a payout account before withdrawing funds")

    operation = await create_payment_operation(
        session=session,
        user_id=user.user_id,
        operation_type=payload.type.value,
        amount=payload.amount,
        idempotency_key=idempotency_key,
        provider=provider,
    )
    if operation.status.value != "PENDING":
        return operation
    if operation.provider == "manual":
        if not settings.MANUAL_PAYMENT_TEST_MODE or settings.STRIPE_CONNECT_ENABLED:
            raise HTTPException(status_code=503, detail="Manual test payments are disabled")
        if operation.amount > settings.MAX_PAYMENT_OPERATION_AMOUNT:
            raise BadRequestException("Payment exceeds the current operation limit")
        return await complete_payment_operation(session, operation.id)
    if not settings.STRIPE_CONNECT_ENABLED:
        raise HTTPException(status_code=503, detail="Stripe payments are disabled")
    if operation.type.value == "DEPOSIT":
        operation, _ = await create_checkout_for_payment_operation(
            session,
            operation.id,
            user.user_id,
        )
    elif operation.type.value == "WITHDRAWAL":
        operation = await process_stripe_withdrawal(
            session,
            operation.id,
            owner_id=user.user_id,
        )
    return operation


@router.post("/{operation_id}/checkout", response_model=PaymentOperationRead)
async def start_payment_checkout(
    operation_id: UUID,
    session: db_session,
    user: CurrentUser,
):
    if not settings.STRIPE_CONNECT_ENABLED:
        raise BadRequestException("Stripe Connect is disabled")
    operation, _ = await create_checkout_for_payment_operation(
        session,
        operation_id,
        user.user_id,
    )
    return operation


@router.post("/{operation_id}/process", response_model=PaymentOperationRead)
async def process_my_stripe_withdrawal(
    operation_id: UUID,
    session: db_session,
    user: WorkerUser,
):
    if not settings.STRIPE_CONNECT_ENABLED:
        raise BadRequestException("Stripe Connect is disabled")
    return await process_stripe_withdrawal(
        session,
        operation_id,
        owner_id=user.user_id,
    )


@router.get("/{operation_id}", response_model=PaymentOperationRead)
async def get_payment_operation(
    operation_id: UUID,
    session: db_session,
    user: CurrentUser,
):
    result = await session.exec(
        select(PaymentOperation).where(
            PaymentOperation.id == operation_id,
            PaymentOperation.user_id == user.user_id,
        )
    )
    operation = result.one_or_none()
    if operation is None:
        raise ResourceNotFoundException("Payment operation")
    return operation
