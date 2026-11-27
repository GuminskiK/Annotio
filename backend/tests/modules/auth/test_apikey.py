from typing import get_args

import pytest
from src.app.deps.users import CurrentUser
from src.app.main import app
from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.CurrentUserContext import CurrentUserContext


def test_create_api_key(authenticated_client):

    response = authenticated_client.post(
        "/apikeys",
        json={"name": "MyKey"},

    )

    assert response.status_code == 201
    assert "key" in response.json()

def test_delete_api_key(authenticated_client):

    create_response = authenticated_client.post("/apikeys", json={"name": "MyKey"})
    key_id = create_response.json()["id"]

    response = authenticated_client.delete(
        f"/apikeys/{key_id}"
    )

    assert response.status_code == 200
    assert response.json() == {"message": "api key revoked"}

def test_get_my_keys(authenticated_client):

    authenticated_client.post("/apikeys", json={"name": "MyKey"})

    response = authenticated_client.get("/apikeys/me")

    assert response.status_code == 200
    assert "key_hint" in response.json()[0]


@pytest.mark.asyncio
async def test_admin_can_revoke_another_users_api_key(
    client,
    user,
    requester_user,
    db_session,
    fake_redis,
    monkeypatch,
):
    api_key = APIKey(
        name="requester key",
        hashed_key="requester-key-hash",
        key_hint="abcd1234",
        user_id=requester_user.id,
    )
    db_session.add(api_key)
    await db_session.commit()
    await fake_redis.set(f"apikey:{api_key.hashed_key}", "cached")

    async def override_current_user() -> CurrentUserContext:
        return CurrentUserContext(
            session_id="admin-session",
            user_id=user.id,
            username=user.username,
            is_superuser=True,
        )

    dependency = get_args(CurrentUser)[1].dependency
    monkeypatch.setitem(app.dependency_overrides, dependency, override_current_user)

    response = client.delete(f"/apikeys/{api_key.id}")

    assert response.status_code == 200
    assert response.json() == {"message": "api key revoked"}
    assert await db_session.get(APIKey, api_key.id) is None
    assert await fake_redis.get(f"apikey:{api_key.hashed_key}") is None
