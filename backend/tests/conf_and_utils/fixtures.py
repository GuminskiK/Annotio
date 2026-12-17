import asyncio
from collections.abc import AsyncGenerator, Callable
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.core.rate_limiting import limiter
from src.app.deps.dbs import db_deps
from src.app.deps.users import auth_dependency
from src.app.main import app
from src.app.modules.audit.services import quality_worker as quality_worker_module
from src.app.modules.auth.models.Users import User
from src.app.modules.finance.models.PaymentOperation import (
    PaymentOperation,
    PaymentOperationType,
)
from src.app.modules.finance.models.Transaction import Transaction, TransactionType
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.finance.services import reconciliation_worker as reconciliation_worker_module
from src.app.modules.monitoring.services import privacy_worker as privacy_worker_module
from backend.src.app.modules.tasks.services.export import export_jobs as export_jobs_module
from tests.conf_and_utils.FakeServices import (
    FakeAsyncRedis,
    FakeMailpit,
    FakeObjectStorage,
)
from tests.conf_and_utils.sql_lite import TestingSessionLocal, engine

limiter.enabled = False


@pytest.fixture
def client_factory(
    db_session: AsyncSession,
    fake_redis: FakeAsyncRedis,
    mailpit: FakeMailpit,
    localstack: FakeObjectStorage,
    monkeypatch: pytest.MonkeyPatch,
):
    async def idle_worker() -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(quality_worker_module, "quality_worker", idle_worker)
    monkeypatch.setattr(privacy_worker_module, "privacy_worker", idle_worker)
    monkeypatch.setattr(export_jobs_module, "export_worker", idle_worker)
    monkeypatch.setattr(reconciliation_worker_module, "reconciliation_worker", idle_worker)

    async def override_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    def override_redis() -> FakeAsyncRedis:
        return fake_redis

    app.dependency_overrides[db_deps.get_session] = override_session
    app.dependency_overrides[db_deps.get_redis] = override_redis
    original_auth_redis = auth_dependency.redis
    original_engine = db_deps.engine
    original_session_factory = db_deps.AsyncSessionLocal
    original_redis = db_deps.redis_url
    setattr(auth_dependency, "redis", fake_redis)
    db_deps.engine = engine
    db_deps.AsyncSessionLocal = TestingSessionLocal
    setattr(db_deps, "redis_url", fake_redis)

    clients: list[TestClient] = []

    def factory() -> TestClient:
        test_client = TestClient(app, base_url="https://testserver")
        test_client.__enter__()
        clients.append(test_client)
        return test_client

    try:
        yield factory
    finally:
        for test_client in reversed(clients):
            test_client.__exit__(None, None, None)
        db_deps.engine = original_engine
        db_deps.AsyncSessionLocal = original_session_factory
        setattr(db_deps, "redis_url", original_redis)
        setattr(auth_dependency, "redis", original_auth_redis)
        app.dependency_overrides.pop(db_deps.get_session, None)
        app.dependency_overrides.pop(db_deps.get_redis, None)


@pytest.fixture
def client(client_factory: Callable[[], TestClient]) -> TestClient:
    return client_factory()


@pytest.fixture
async def wallet(db_session: AsyncSession, user: User) -> Wallet:
    result = await db_session.get(Wallet, user.id)
    assert result is not None
    return result


@pytest.fixture
def transaction_factory(wallet: Wallet):
    def factory(
        amount: Decimal = Decimal("10.00"),
        transaction_type: TransactionType = TransactionType.DEPOSIT,
    ) -> Transaction:
        return Transaction(wallet_id=wallet.user_id, amount=amount, type=transaction_type)

    return factory


@pytest.fixture
async def payment_operation_factory(finance_user: User, db_session: AsyncSession):
    async def factory(
        amount: Decimal = Decimal("10.00"),
        operation_type: PaymentOperationType = PaymentOperationType.DEPOSIT,
    ) -> PaymentOperation:
        operation = PaymentOperation(user_id=finance_user.id, amount=amount, type=operation_type)
        db_session.add(operation)
        await db_session.commit()
        await db_session.refresh(operation)
        return operation

    return factory
