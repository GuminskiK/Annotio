import base64
import secrets
from uuid import uuid4

import pyotp
import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlmodel import func, select

from src.app.core.config import Settings, settings
from src.app.modules.auth.models.BackupCodes import BackupCode
from src.app.modules.auth.models.Users import User
from src.app.modules.auth.utils.auth_utils import get_password_hash
from src.app.modules.auth.utils.totp_crypto import (
    decrypt_totp_secret,
    encrypt_totp_secret,
)


def test_totp_key_is_required_valid_and_separate(monkeypatch):
    monkeypatch.delenv("TOTP_ENCRYPTION_KEY", raising=False)
    with pytest.raises(ValidationError, match="TOTP_ENCRYPTION_KEY"):
        Settings(_env_file=None)
    with pytest.raises(ValidationError, match="TOTP_ENCRYPTION_KEY"):
        Settings(_env_file=None, TOTP_ENCRYPTION_KEY="invalid")

    email_key = base64.b64encode(secrets.token_bytes(32)).decode()
    assignment_key = base64.b64encode(secrets.token_bytes(32)).decode()
    for duplicate in (email_key, assignment_key):
        with pytest.raises(ValidationError, match="TOTP_ENCRYPTION_KEY must differ"):
            Settings(
                _env_file=None,
                EMAIL_ENCRYPTION_KEY=email_key,
                ASSIGNMENT_ENCRYPTION_KEY=assignment_key,
                TOTP_ENCRYPTION_KEY=duplicate,
            )


def test_totp_ciphertext_is_bound_to_user_and_rejects_plaintext():
    user_id = uuid4()
    secret = pyotp.random_base32()
    ciphertext = encrypt_totp_secret(secret, user_id)
    assert decrypt_totp_secret(ciphertext, user_id) == secret
    with pytest.raises(ValueError):
        decrypt_totp_secret(ciphertext, uuid4())
    with pytest.raises(ValueError):
        decrypt_totp_secret(secret, user_id)


@pytest.mark.asyncio
async def test_enable_2fa(authenticated_client, user, db_session):


    setup_response = authenticated_client.post("/2fa/setup")
    assert setup_response.status_code == 200
    setup_data = setup_response.json()
    assert setup_data["secret"]
    assert setup_data["qr_code_uri"].startswith("otpauth://")

    totp_code = pyotp.TOTP(setup_data["secret"]).now()
    enable_response = authenticated_client.post("/2fa/enable", json={"code": totp_code})

    assert enable_response.status_code == 200
    enable_data = enable_response.json()
    assert enable_data["message"] == "2FA successfully enabled"
    assert len(enable_data["backup_codes"]) == 10

    refreshed_user = await db_session.get(User, user.id)
    assert refreshed_user is not None
    assert refreshed_user.is_totp_enabled is True
    stored = await db_session.execute(
        text("SELECT totp_secret FROM user WHERE id = :id"), {"id": user.id.hex}
    )
    ciphertext = stored.scalar_one()
    assert ciphertext.startswith("gcm:v1:")
    assert setup_data["secret"] not in ciphertext
    assert decrypt_totp_secret(ciphertext, user.id) == setup_data["secret"]

    backup_count = await db_session.exec(
        select(func.count())
        .select_from(BackupCode)
        .where(BackupCode.user_id == user.id)
    )
    assert backup_count.one() == 10

@pytest.mark.asyncio
async def test_enable_2fa_with_invalid_code(authenticated_client, user):

    setup_response = authenticated_client.post("/2fa/setup")
    assert setup_response.status_code == 200
    setup_data = setup_response.json()
    assert setup_data["secret"]
    assert setup_data["qr_code_uri"].startswith("otpauth://")

    invalid_code = "123456"
    enable_response = authenticated_client.post("/2fa/enable", json={"code": invalid_code})

    assert enable_response.status_code == 401
    enable_data = enable_response.json()
    assert enable_data["detail"] == "Invalid 2FA code"

@pytest.mark.asyncio
async def test_enable_2fa_without_setup(authenticated_client, user):

    enable_response = authenticated_client.post("/2fa/enable", json={"code": "123456"})

    assert enable_response.status_code == 400
    enable_data = enable_response.json()
    assert enable_data["detail"] == "2FA setup not initiated"

@pytest.mark.asyncio
async def test_enable_2fa_when_already_enabled(authenticated_client, user, db_session):
    user.is_totp_enabled = True
    await db_session.commit()

    setup_response = authenticated_client.post("/2fa/setup")
    setup_response = setup_response.json()
    assert setup_response["detail"] == "2FA is already enabled"


@pytest.mark.asyncio
async def test_disable_2fa_with_backup_code_consumes_codes(
    authenticated_client,
    user,
    db_session,
):
    setup_response = authenticated_client.post("/2fa/setup")
    setup_data = setup_response.json()
    enable_response = authenticated_client.post(
        "/2fa/enable",
        json={"code": pyotp.TOTP(setup_data["secret"]).now()},
    )
    backup_code = enable_response.json()["backup_codes"][0]

    disable_response = authenticated_client.post(
        "/2fa/disable",
        json={"code": backup_code.lower()},
    )

    assert disable_response.status_code == 200, disable_response.text
    refreshed_user = await db_session.get(User, user.id)
    assert refreshed_user is not None
    assert refreshed_user.is_totp_enabled is False
    assert refreshed_user.totp_secret is None
    remaining_codes = await db_session.exec(
        select(func.count())
        .select_from(BackupCode)
        .where(BackupCode.user_id == user.id)
    )
    assert remaining_codes.one() == 0


@pytest.mark.asyncio
async def test_disable_2fa_with_totp_code(authenticated_client, user, db_session):
    setup = authenticated_client.post("/2fa/setup").json()
    code = pyotp.TOTP(setup["secret"]).now()
    assert authenticated_client.post("/2fa/enable", json={"code": code}).status_code == 200
    code = pyotp.TOTP(setup["secret"]).now()
    assert authenticated_client.post("/2fa/disable", json={"code": code}).status_code == 200
    await db_session.refresh(user)
    assert user.totp_secret is None


@pytest.mark.asyncio
@pytest.mark.parametrize("use_backup_code", [False, True])
async def test_login_with_2fa(client, user, db_session, fake_redis, monkeypatch, use_backup_code):
    monkeypatch.setattr(settings, "MFA_PENDING_TTL_SECONDS", 123)
    user.is_totp_enabled = True
    secret = pyotp.random_base32()
    user.totp_secret = encrypt_totp_secret(secret, user.id)
    if use_backup_code:
        db_session.add(BackupCode(user_id=user.id, code_hash=get_password_hash("ABCD1234")))
    await db_session.commit()

    mfa_code = "ABCD1234" if use_backup_code else pyotp.TOTP(secret).now()

    login_response = client.post(
        "/auth/login",
        data={
            "username": "TestUser",
            "password": "TestPassword123!",
        },
    )
    assert login_response.status_code == 202
    login_data = login_response.json()
    assert login_data["status"] == "mfa_required"
    assert "mfa_token" in login_data

    mfa_token = login_data["mfa_token"]
    assert fake_redis.expires[f"mfa_pending:{mfa_token}"] == 123

    mfa_response = client.post(
        "/auth/login/mfa",
        json={"mfa_token": mfa_token, "mfa_code": mfa_code},
    )
    assert mfa_response.status_code == 200
    mfa_data = mfa_response.json()
    assert mfa_data["message"] == "Logged in successfully!"
    if use_backup_code:
        remaining_codes = await db_session.exec(
            select(func.count()).select_from(BackupCode).where(BackupCode.user_id == user.id)
        )
        assert remaining_codes.one() == 0

