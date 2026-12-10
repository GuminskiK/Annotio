

from uuid import uuid4
from typing import Any, get_args
from fastapi.testclient import TestClient
import pytest
import pytest_asyncio
from src.app.main import app
from tests.conf_and_utils.variables_and_payloads import (
    TEST_USER_EMAIL, TEST_USER_PASSWORD, TEST_USER_USERNAME,
    TEST_REQUESTER_USERNAME, TEST_REQUESTER_EMAIL, TEST_REQUESTER_PASSWORD
)
from src.app.modules.finance.models.Wallet import Wallet
from sqlmodel.ext.asyncio.session import AsyncSession
from src.app.modules.auth.utils.auth_utils import get_password_hash
from src.app.modules.auth.utils.users_utils import get_blind_index
from src.app.modules.auth.utils.email_crypto import encrypt_email
from src.app.deps.users import AdminUser, CurrentUser, auth_dependency
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.auth.models.CurrentUserContext import CurrentUserContext

# Tworzymy użytkowników

@pytest_asyncio.fixture
async def user(db_session: AsyncSession) -> User:
    fresh_user = User(
        id=uuid4(),
        username=TEST_USER_USERNAME,
        email=encrypt_email(TEST_USER_EMAIL),
        is_activated=True,
        hashed_password=get_password_hash(TEST_USER_PASSWORD),
        email_blind_index=get_blind_index(TEST_USER_EMAIL),
    )
    db_session.add(fresh_user)
    db_session.add(Wallet(user_id=fresh_user.id))
    await db_session.commit()
    await db_session.refresh(fresh_user)
    fresh_user.email = TEST_USER_EMAIL
    return fresh_user

@pytest_asyncio.fixture
async def requester_user(db_session: AsyncSession) -> User:
    requester_user = User(
        id=uuid4(),
        username=TEST_REQUESTER_USERNAME,
        email=encrypt_email(TEST_REQUESTER_EMAIL),
        is_activated=True,
        hashed_password=get_password_hash(TEST_REQUESTER_PASSWORD),
        email_blind_index=get_blind_index(TEST_REQUESTER_EMAIL),
        roles=[Role.CLIENT],
    )
    db_session.add(requester_user)
    db_session.add(Wallet(user_id=requester_user.id))
    await db_session.commit()
    await db_session.refresh(requester_user)
    requester_user.email = TEST_REQUESTER_EMAIL
    return requester_user

# Zalogowani użytkownicy

@pytest.fixture
def authenticated_client(client_factory, user: User) -> TestClient:
    client = client_factory()
    response = client.post(
        "/auth/login",
        data={
            "username": TEST_USER_USERNAME,
            "password": TEST_USER_PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    assert client.cookies.get("session_id") is not None
    csrf_response = client.get("/auth/csrf")
    assert csrf_response.status_code == 200, csrf_response.text
    client.headers.update({"X-CSRF-Token": csrf_response.json()["csrf_token"]})
    return client

@pytest.fixture
def requester_client(client_factory, requester_user: User) -> TestClient:
    client = client_factory()
    response = client.post(
        "/auth/login",
        data={
            "username": TEST_REQUESTER_USERNAME,
            "password": TEST_REQUESTER_PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    assert client.cookies.get("session_id") is not None
    csrf_response = client.get("/auth/csrf")
    assert csrf_response.status_code == 200, csrf_response.text
    client.headers.update({"X-CSRF-Token": csrf_response.json()["csrf_token"]})

    response = client.patch(
        f"/users/{requester_user.id}/roles",
        json={"role": "client"},
    )

    return client

# Admin context

@pytest.fixture
def admin_context() -> CurrentUserContext:
    return CurrentUserContext(
        session_id="test-admin-session",
        user_id=uuid4(),
        username="test-admin",
        is_superuser=True,
        is_totp_enabled=False,
    )


@pytest.fixture
def override_admin(admin_context: CurrentUserContext):
    dependency = get_args(AdminUser)[1].dependency

    async def override() -> CurrentUserContext:
        return admin_context

    app.dependency_overrides[dependency] = override
    yield admin_context
    app.dependency_overrides.pop(dependency, None)