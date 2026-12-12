from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header
from sqlmodel import select
from src.app.core.config import settings
from src.app.core.exceptions import (
    BadRequestException,
    ForbiddenException,
    ResourceNotFoundException,
)
from src.app.deps.dbs import db_session
from src.app.deps.users import AdminUser, CurrentUser, WorkerUser
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationAdminRead,
    PaymentOperationComplete,
    PaymentOperationCreate,
    PaymentOperationRead,
)
from src.app.modules.finance.services.payment_operation_service import (
    approve_stripe_payment_operation,
    complete_payment_operation,
    create_checkout_for_payment_operation,
    create_payment_operation,
    fetch_pending_payment_operations,
    process_stripe_withdrawal,
    reject_payment_operation,
)
from src.app.modules.finance.services.stripe_connect_service import (
    get_connected_account_status,
)

router = APIRouter(prefix="/payment-operations", tags=["payment-operations"])

@router.get("/mine", response_model=list[PaymentOperationRead])
async def get_my_payment_operations(session: db_session, user: CurrentUser):
    result = await session.exec(
        select(PaymentOperation)
        .where(PaymentOperation.user_id == user.user_id)
        .order_by(PaymentOperation.created_at.desc())
    )
    return result.all()


@router.get("/pending", response_model=list[PaymentOperationAdminRead])
async def get_pending_payment_operations(session: db_session, admin: AdminUser):
    return await fetch_pending_payment_operations(session)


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

    provider = "stripe" if settings.STRIPE_CONNECT_ENABLED else "manual"
    requires_admin_approval = (
        not settings.STRIPE_CONNECT_ENABLED
        or payload.amount > settings.MAX_WITHDRAWAL_AMOUNT_WITHOUT_APPROVAL
    )
    if (
        settings.STRIPE_CONNECT_ENABLED
        and payload.type.value == "WITHDRAWAL"
    ):
        account_owner = await session.get(User, user.user_id)
        if account_owner is None or not account_owner.stripe_account_id:
            raise BadRequestException("Connect a payout account before withdrawing funds")
        status = await get_connected_account_status(account_owner.stripe_account_id)
        if not status["payouts_enabled"]:
            raise BadRequestException("Complete Stripe payout account verification first")

    operation = await create_payment_operation(
        session=session,
        user_id=user.user_id,
        operation_type=payload.type.value,
        amount=payload.amount,
        idempotency_key=idempotency_key,
        provider=provider,
        requires_admin_approval=requires_admin_approval,
    )
    if operation.provider != "stripe" or operation.status.value != "PENDING":
        return operation
    if operation.type.value == "DEPOSIT" and not operation.requires_admin_approval:
        operation, _ = await create_checkout_for_payment_operation(
            session,
            operation.id,
            user.user_id,
        )
    elif operation.type.value == "WITHDRAWAL" and not operation.requires_admin_approval:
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
        from src.app.core.exceptions import ResourceNotFoundException
        raise ResourceNotFoundException("Payment operation")
    return operation


@router.post("/{operation_id}/complete", response_model=PaymentOperationRead)
async def complete_payment_operation_for_local_demo(
    operation_id: UUID,
    payload: PaymentOperationComplete,
    session: db_session,
    admin: AdminUser,
):
    """Complete a manual demo operation or approve a Stripe operation."""
    operation_result = await session.exec(
        select(PaymentOperation)
        .where(PaymentOperation.id == operation_id)
        .with_for_update()
    )
    operation = operation_result.one_or_none()
    if operation is None:
        raise ResourceNotFoundException("Payment operation")
    if operation.provider == "stripe":
        return await approve_stripe_payment_operation(session, operation_id)
    return await complete_payment_operation(
        session=session,
        operation_id=operation_id,
        provider_reference=payload.provider_reference,
    )


@router.post("/{operation_id}/reject", response_model=PaymentOperationRead)
async def reject_payment_operation_for_admin(
    operation_id: UUID,
    session: db_session,
    admin: AdminUser,
):
    return await reject_payment_operation(session, operation_id)