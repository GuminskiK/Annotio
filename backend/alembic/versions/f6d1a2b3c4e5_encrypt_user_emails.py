"""encrypt user email addresses

Revision ID: f6d1a2b3c4e5
Revises: e07b2a1c9f43
Create Date: 2026-12-07
"""
import hmac
import hashlib
import os
import base64
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

revision: str = "f6d1a2b3c4e5"
down_revision: str | None = "e07b2a1c9f43"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _email_encryption_key() -> bytes:
    key = os.getenv("EMAIL_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("EMAIL_ENCRYPTION_KEY is required")
    return base64.b64decode(key)


def _encrypt_email(email: str) -> str:
    nonce = os.urandom(12)
    ciphertext = AESGCM(_email_encryption_key()).encrypt(
        nonce,
        email.strip().lower().encode("utf-8"),
        b"annotio:user-email:v1",
    )
    payload = nonce + ciphertext
    return "gcm:v1:" + base64.urlsafe_b64encode(payload).decode("ascii")


def _decrypt_gcm_email(email: str) -> str:
    payload = base64.urlsafe_b64decode(email.removeprefix("gcm:v1:"))
    nonce, ciphertext = payload[:12], payload[12:]
    return AESGCM(_email_encryption_key()).decrypt(
        nonce,
        ciphertext,
        b"annotio:user-email:v1",
    ).decode("utf-8")


def _blind_index(email: str) -> str:
    key = os.getenv("EMAIL_BLIND_INDEX_KEY")
    if not key:
        raise RuntimeError("EMAIL_BLIND_INDEX_KEY is required")
    normalized = email.strip().lower().encode("utf-8")
    return hmac.new(
        key.encode("utf-8"),
        normalized,
        hashlib.sha256,
    ).hexdigest()


def upgrade() -> None:
    if op.get_context().as_sql:
        return

    connection = op.get_bind()
    rows = connection.execute(
        sa.text("SELECT id, email, email_blind_index FROM \"user\"")
    ).all()

    for row in rows:
        plaintext = row.email
        if plaintext.startswith("gcm:v1:"):
            plaintext = _decrypt_gcm_email(plaintext)
        encrypted = _encrypt_email(plaintext)

        connection.execute(
            sa.text(
                'UPDATE "user" '
                "SET email = :email, email_blind_index = :blind_index "
                "WHERE id = :user_id"
            ),
            {
                "email": encrypted,
                "blind_index": _blind_index(plaintext),
                "user_id": row.id,
            },
        )


def downgrade() -> None:
    if op.get_context().as_sql:
        return

    connection = op.get_bind()
    rows = connection.execute(
        sa.text('SELECT id, email FROM "user"')
    ).all()

    for row in rows:
        plaintext = _decrypt_gcm_email(row.email)
        connection.execute(
            sa.text(
                'UPDATE "user" '
                "SET email = :email, email_blind_index = :blind_index "
                "WHERE id = :user_id"
            ),
            {
                "email": plaintext,
                "blind_index": hashlib.sha256(
                    f"{os.getenv('SECRET_KEY', '')}{plaintext}".encode("utf-8")
                ).hexdigest(),
                "user_id": row.id,
            },
        )
