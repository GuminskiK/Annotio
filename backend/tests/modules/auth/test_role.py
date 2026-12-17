import json

import pytest
from sqlmodel import select
from src.app.modules.audit.models.QualityMetric import QualityMetric
from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.SessionData import SessionData
from src.app.modules.auth.models.Users import Role, User


@pytest.mark.asyncio
async def test_superuser_can_grant_superuser_status(client, user, override_admin, db_session):
    response = client.patch(
        f"/users/change_role/{user.id}",
        params={"is_superuser": True},
    )

    assert response.status_code == 200
    assert response.json()["is_superuser"] is True

    result = await db_session.exec(select(User).where(User.id == user.id))
    updated_user = result.one()
    assert updated_user.is_superuser is True


@pytest.mark.asyncio
async def test_superuser_can_add_business_role(client, user, override_admin, db_session):
    response = client.patch(
        f"/users/{user.id}/roles",
        json={"role": "auditor"},
    )

    assert response.status_code == 200
    assert response.json()["roles"] == ["worker", "auditor"]

    result = await db_session.exec(select(User).where(User.id == user.id))
    updated_user = result.one()
    assert [getattr(role, "value", role) for role in updated_user.roles] == ["worker", "auditor"]


@pytest.mark.asyncio
async def test_regular_user_cannot_grant_superuser_status(authenticated_client, user):
    response = authenticated_client.patch(
        f"/users/change_role/{user.id}",
        params={"is_superuser": True},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Only admin can perform this action"


@pytest.mark.asyncio
async def test_user_can_add_auditor_and_requester_roles_to_self(authenticated_client):
    auditor_response = authenticated_client.patch(
        "/users/me/access",
        json={"role": "auditor"},
    )
    assert auditor_response.status_code == 200
    assert "auditor" in auditor_response.json()["roles"]

    requester_response = authenticated_client.patch(
        "/users/me/access",
        json={"role": "requester"},
    )
    assert requester_response.status_code == 200
    assert "requester" in requester_response.json()["roles"]


@pytest.mark.asyncio
async def test_requester_role_adds_auditor_and_unlocks_campaign_creation(
    authenticated_client,
):
    denied_response = authenticated_client.post(
        "/campaigns",
        json={
            "title": "Requester-owned campaign",
            "description": "Test campaign",
            "auto_accept_delay_hours": 48,
        },
    )
    assert denied_response.status_code == 403

    response = authenticated_client.patch(
        "/users/me/access",
        json={"role": "requester"},
    )
    assert response.status_code == 200
    assert response.json()["roles"] == ["worker", "requester", "auditor"]

    campaign_response = authenticated_client.post(
        "/campaigns",
        json={
            "title": "Requester-owned campaign",
            "description": "Test campaign",
            "auto_accept_delay_hours": 48,
        },
    )
    assert campaign_response.status_code == 201
    assert campaign_response.json()["requester_id"] == response.json()["id"]


@pytest.mark.asyncio
async def test_adding_existing_requester_role_adds_missing_auditor(
    authenticated_client,
    user,
    db_session,
):
    user.roles = [Role.WORKER, Role.REQUESTER]
    db_session.add(user)
    await db_session.commit()

    response = authenticated_client.patch(
        "/users/me/access",
        json={"role": "requester"},
    )

    assert response.status_code == 200
    assert response.json()["roles"] == ["worker", "requester", "auditor"]


@pytest.mark.asyncio
async def test_worker_only_endpoints_reject_accounts_without_worker_role(
    authenticated_client,
    user,
    db_session,
):
    user.roles = [Role.REQUESTER]
    db_session.add(user)
    await db_session.commit()

    response = authenticated_client.get("/task_assignments/mine")
    assert response.status_code == 403
    assert authenticated_client.get("/tasks").status_code == 403
    assert authenticated_client.get("/campaigns/mine").status_code == 200
    assert authenticated_client.get("/task_assignments/review-queue").status_code == 403


def test_monitoring_and_user_management_endpoints_are_admin_only(authenticated_client):
    assert authenticated_client.get("/containers/").status_code == 403
    assert authenticated_client.get("/privacy").status_code == 403
    assert authenticated_client.get("/users").status_code == 403

@pytest.mark.asyncio
async def test_user_cannot_self_assign_worker_role(authenticated_client):
    response = authenticated_client.patch(
        "/users/me/access",
        json={"role": "worker"},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_admin_can_block_user_and_revoke_sessions_and_api_key(
    client,
    user,
    override_admin,
    db_session,
    fake_redis,
):
    assert user.email.startswith("gcm:v1:")
    session_id = "session-to-revoke"
    session_data = SessionData(
        session_id=session_id,
        created_at="2026-01-01T00:00:00+00:00",
        device="test device",
        ip="127.0.0.1",
        user_id=user.id,
        username=user.username,
    )
    await fake_redis.set(f"session:{session_id}", session_data.model_dump_json())
    await fake_redis.sadd(f"user_session:{user.id}", session_id)

    api_key = APIKey(
        name="admin test key",
        hashed_key="admin-test-key-hash",
        key_hint="abcd1234",
        user_id=user.id,
    )
    db_session.add(api_key)
    db_session.add(QualityMetric(user_id=user.id))
    await db_session.commit()
    await fake_redis.set(f"apikey:{api_key.hashed_key}", "cached")

    response = client.patch(f"/users/{user.id}/blocked", json={"is_blocked": True})

    assert response.status_code == 200
    assert response.json()["is_blocked"] is True
    assert await fake_redis.get(f"session:{session_id}") is None
    assert await fake_redis.get(f"apikey:{api_key.hashed_key}") is None

    metric = await db_session.get(QualityMetric, user.id)
    assert metric is not None
    assert metric.blocked is True

    response = client.patch(f"/users/{user.id}/blocked", json={"is_blocked": False})

    assert response.status_code == 200
    assert response.json()["is_blocked"] is False
    assert await fake_redis.get(f"session:{session_id}") is None
    cached_key = await fake_redis.get(f"apikey:{api_key.hashed_key}")
    assert json.loads(cached_key)["session_id"] == f"api-key:{api_key.id}"
