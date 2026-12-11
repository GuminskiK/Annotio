import hashlib

import pytest

from src.app.modules.auth.models.Users import User


@pytest.mark.asyncio
async def test_stale_session_is_rejected_after_account_block(
    authenticated_client,
    db_session,
    user: User,
):
    user.is_blocked = True
    db_session.add(user)
    await db_session.commit()

    response = authenticated_client.get("/users/me")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_stale_api_key_cache_is_rejected_after_key_revocation(
    requester_client,
    client,
    db_session,
    fake_redis,
    requester_user: User,
):
    create_response = requester_client.post(
        "/apikeys",
        json={"name": "Revocation test"},
    )
    assert create_response.status_code == 201
    api_key = create_response.json()["key"]
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()

    cached_key = await fake_redis.get(f"apikey:{key_hash}")
    assert cached_key is not None
    requester_user.is_blocked = True
    db_session.add(requester_user)
    await db_session.commit()

    # Simulate a missed cache invalidation; authorization must still fail closed.
    await fake_redis.set(f"apikey:{key_hash}", cached_key)
    response = client.get(
        "/export/campaign/00000000-0000-0000-0000-000000000000",
        headers={"X-API-Key": api_key},
    )

    assert response.status_code == 401
    assert await fake_redis.get(f"apikey:{key_hash}") is None


def test_cookie_authenticated_mutations_reject_untrusted_origins(authenticated_client):
    response = authenticated_client.patch(
        "/users/me/access",
        json={"role": "auditor"},
        headers={
            "Origin": "https://attacker.example",
            "Sec-Fetch-Site": "cross-site",
        },
    )

    assert response.status_code == 403
