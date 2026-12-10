import hashlib
import json
import secrets

import pytest
from src.app.core.config import settings
from src.app.modules.auth.models.SessionData import SessionData
from src.app.modules.auth.services.session_service import getSessionsByUserId
from tests.conf_and_utils.variables_and_payloads import (
    TEST_USER_PASSWORD,
    TEST_USER_USERNAME,
)


@pytest.mark.asyncio
async def test_login_ok(client, user, fake_redis):
    response = client.post(
        "/auth/login",
        data={"username": TEST_USER_USERNAME, "password": TEST_USER_PASSWORD},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["message"] == "Logged in successfully!"

    session_cookie = response.cookies.get(settings.SESSION_COOKIE_NAME)
    assert session_cookie is not None
    session_id, verifier = session_cookie.split(".", 1)
    assert len(session_id) == 22
    assert len(verifier) == 43

    session_key = f"session:{session_id}"
    assert session_key in fake_redis.data
    stored_session_json = fake_redis.data[session_key]
    session_data = json.loads(stored_session_json)

    assert session_data["session_id"] == session_id
    assert session_data["verifier_hash"] == hashlib.sha256(
        verifier.encode("ascii")
    ).hexdigest()
    assert verifier not in stored_session_json
    assert session_data["user_id"] == str(user.id)
    assert session_data["username"] == TEST_USER_USERNAME
    assert session_data["remember_me"] is False
    assert fake_redis.expires[session_key] == settings.SESSION_TTL

    user_sessions_key = f"user_session:{user.id}"
    assert session_id in fake_redis.data[user_sessions_key]

    sessions_response = client.get("/sessions/me")
    assert sessions_response.status_code == 200
    assert sessions_response.json()[0]["session_id"] == session_id
    assert "verifier_hash" not in sessions_response.json()[0]


@pytest.mark.asyncio
async def test_login_rejects_invalid_session_verifier(
    client,
    user,
    fake_redis,
):
    response = client.post(
        "/auth/login",
        data={"username": TEST_USER_USERNAME, "password": TEST_USER_PASSWORD},
    )
    assert response.status_code == 200

    session_cookie = response.cookies.get(settings.SESSION_COOKIE_NAME)
    assert session_cookie is not None
    session_id, _ = session_cookie.split(".", 1)

    client.cookies.set(
        settings.SESSION_COOKIE_NAME,
        f"{session_id}.{secrets.token_urlsafe(32)}",
    )
    protected_response = client.get("/users/me")

    assert protected_response.status_code == 401
    assert f"session:{session_id}" in fake_redis.data


@pytest.mark.asyncio
async def test_legacy_session_is_removed_from_user_index(fake_redis, user):
    session_id = "legacy-session"
    legacy_session = SessionData(
        session_id=session_id,
        created_at="2026-01-01T00:00:00+00:00",
        device="test",
        ip=None,
        user_id=user.id,
        username=user.username,
    )
    await fake_redis.set(
        f"session:{session_id}",
        legacy_session.model_dump_json(),
    )
    await fake_redis.sadd(f"user_session:{user.id}", session_id)

    active_sessions = await getSessionsByUserId(fake_redis, user.id)

    assert active_sessions == []
    assert f"session:{session_id}" not in fake_redis.data
    assert session_id not in fake_redis.data[f"user_session:{user.id}"]


@pytest.mark.asyncio
async def test_login_no_username(client, user, fake_redis):
    response = client.post(
        "/auth/login",
        data={"password": TEST_USER_PASSWORD},
    )
    assert response.status_code == 401
    assert not fake_redis.data

@pytest.mark.asyncio
async def test_login_no_password(client, user, fake_redis):
    response = client.post(
        "/auth/login",
        data={"username": TEST_USER_USERNAME},
    )
    assert response.status_code == 401
    assert not fake_redis.data

@pytest.mark.asyncio
async def test_login_bad_password(client, user, fake_redis):
    response = client.post(
        "/auth/login",
        data={"username": TEST_USER_USERNAME, "password": "wrong"},
    )
    assert response.status_code == 401
    assert not fake_redis.data

@pytest.mark.asyncio
async def test_blocked_user_cannot_log_in(client, user, db_session, fake_redis):
    user.is_blocked = True
    db_session.add(user)
    await db_session.commit()

    response = client.post(
        "/auth/login",
        data={"username": TEST_USER_USERNAME, "password": TEST_USER_PASSWORD},
    )

    assert response.status_code == 401
    assert not fake_redis.data

@pytest.mark.asyncio
async def test_logout(client, user, fake_redis):
    response = client.post(
        "/auth/login",
        data={"username": TEST_USER_USERNAME, "password": TEST_USER_PASSWORD},
    )
    assert response.status_code == 200

    session_cookie = response.cookies.get(settings.SESSION_COOKIE_NAME)
    assert session_cookie is not None
    session_id, _ = session_cookie.split(".", 1)

    csrf_response = client.get("/auth/csrf")
    assert csrf_response.status_code == 200
    assert csrf_response.headers["cache-control"] == "no-store"
    logout_response = client.post(
        "/auth/logout",
        headers={"X-CSRF-Token": csrf_response.json()["csrf_token"]},
    )
    assert logout_response.status_code == 200
    assert logout_response.json()["message"] == "Logged out successfully!"

    session_key = f"session:{session_id}"
    assert session_key not in fake_redis.data
    assert f"session_csrf:{session_id}" not in fake_redis.data


@pytest.mark.asyncio
async def test_authenticated_mutations_require_valid_csrf_token(client, user):
    login_response = client.post(
        "/auth/login",
        data={"username": TEST_USER_USERNAME, "password": TEST_USER_PASSWORD},
    )
    assert login_response.status_code == 200

    missing_token_response = client.post("/auth/logout")
    assert missing_token_response.status_code == 403

    csrf_response = client.get("/auth/csrf")
    assert csrf_response.status_code == 200
    csrf_token = csrf_response.json()["csrf_token"]

    invalid_token_response = client.post(
        "/auth/logout",
        headers={"X-CSRF-Token": "invalid-token"},
    )
    assert invalid_token_response.status_code == 403

    valid_token_response = client.post(
        "/auth/logout",
        headers={"X-CSRF-Token": csrf_token},
    )
    assert valid_token_response.status_code == 200


def test_login_rejects_cross_site_origin(client):
    response = client.post(
        "/auth/login",
        data={},
        headers={
            "Origin": "https://attacker.example",
            "Sec-Fetch-Site": "cross-site",
        },
    )

    assert response.status_code == 403


def test_csrf_header_is_allowed_by_cors(client):
    response = client.options(
        "/auth/logout",
        headers={
            "Origin": "http://localhost",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-csrf-token",
        },
    )

    assert response.status_code == 200
    assert (
        "x-csrf-token"
        in response.headers["access-control-allow-headers"].lower()
    )