import pytest

from src.app.core.rate_limiting import limiter


@pytest.mark.asyncio
async def test_sensitive_auth_endpoints_have_tighter_ip_limits(client, monkeypatch):
    monkeypatch.setattr(limiter, "enabled", True)

    login_responses = [
        client.post("/auth/login", data={})
        for _ in range(6)
    ]
    assert [response.status_code for response in login_responses] == [
        401,
        401,
        401,
        401,
        401,
        429,
    ]

    reset_responses = [
        client.post("/users/forgot_password", json={"email": "missing@example.com"})
        for _ in range(4)
    ]
    assert [response.status_code for response in reset_responses] == [
        200,
        200,
        200,
        429,
    ]
