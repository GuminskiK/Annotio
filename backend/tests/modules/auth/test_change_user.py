import pytest
import re
from fastapi import BackgroundTasks
from src.app.modules.auth.models.Users import User
from tests.conf_and_utils.variables_and_payloads import (
    TEST_USER_EMAIL,
    TEST_USER_USERNAME,
)
from sqlmodel import select
from src.app.modules.auth.utils.auth_utils import verify_password
from src.app.core.exceptions import InvalidTokenException
from src.app.core.config import settings
from src.app.modules.auth.utils.jwt import decode_token
from src.app.modules.auth.services.users_service import (
    change_password,
    send_change_password_mail,
)

NEW_PASSWORD = "NewTestPassword123!"

@pytest.mark.asyncio
async def test_change_password(client, user, db_session, mailpit, fake_redis):

    background_tasks = BackgroundTasks()
    await db_session.refresh(user)
    await send_change_password_mail(
        db_session,
        fake_redis,
        TEST_USER_EMAIL,
        background_tasks,
    )
    await background_tasks()

    assert len(mailpit.messages) == 1

    message = mailpit.messages[0]
    email_body = str(message.body)

    match = re.search(r'/reset-password\?token=([^"<\s]+)', email_body)
    assert match is not None

    password_reset_token = match.group(1)
    token_payload = decode_token(password_reset_token)
    reset_key = f"password_reset:{token_payload['jti']}"
    assert fake_redis.data[reset_key] == str(user.id)
    assert 0 < fake_redis.expires[reset_key] <= (
        settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES * 60
    )

    await change_password(
        db_session,
        fake_redis,
        password_reset_token,
        NEW_PASSWORD,
    )

    with pytest.raises(InvalidTokenException):
        await change_password(
            db_session,
            fake_redis,
            password_reset_token,
            "AnotherPassword123!",
        )

    result = await db_session.exec(
        select(User).where(User.username == TEST_USER_USERNAME)
    )

    user = result.one()

    assert user.hashed_password != NEW_PASSWORD
    assert verify_password(NEW_PASSWORD, user.hashed_password)

@pytest.mark.asyncio
async def test_no_email_for_password_reset(db_session, mailpit, fake_redis):
    background_tasks = BackgroundTasks()
    response = await send_change_password_mail(
        db_session,
        fake_redis,
        "nonexistent@example.com",
        background_tasks,
    )
    assert response["message"].startswith("If an account")

    assert len(mailpit.messages) == 0


@pytest.mark.asyncio
async def test_invalid_token_for_password_reset(client):
    invalid_token = "invalidtoken"

    activation_response = client.patch(
        f"/users/change_password/{invalid_token}",
        json={"plain_password": NEW_PASSWORD}
    )
    assert activation_response.status_code == 400

@pytest.mark.asyncio
async def test_username_change(authenticated_client, user, db_session):
    new_username = "NewTestUser"

    response = authenticated_client.patch(
        "/users/me",
        json={"username": new_username}
    )

    assert response.status_code == 200

    result = await db_session.exec(
        select(User).where(User.id == user.id)
    )
    updated_user = result.one()

    assert updated_user.username == new_username

@pytest.mark.asyncio
async def test_password_change(authenticated_client, user, db_session):

    response = authenticated_client.patch(
        "/users/me",
        json={"plain_password": NEW_PASSWORD}
    )

    assert response.status_code == 200

    result = await db_session.exec(
        select(User).where(User.id == user.id)
    )
    updated_user = result.one()

    assert verify_password(NEW_PASSWORD, updated_user.hashed_password)


@pytest.mark.asyncio
async def test_admin_can_change_user_password(client, user, override_admin, db_session):
    response = client.patch(
        f"/users/{user.id}",
        json={"username": "new_name-123", "plain_password": NEW_PASSWORD},
    )
    assert response.status_code == 200
    await db_session.refresh(user)
    assert user.username == "new_name-123"
    assert verify_password(NEW_PASSWORD, user.hashed_password)