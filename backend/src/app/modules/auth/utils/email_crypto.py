import base64
import binascii
import hashlib
import hmac
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.app.core.config import settings


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_email_blind_index(email: str) -> str:
    normalized = normalize_email(email).encode("utf-8")
    key = settings.EMAIL_BLIND_INDEX_KEY.encode("utf-8")
    return hmac.new(key, normalized, hashlib.sha256).hexdigest()


def encrypt_email(email: str) -> str:
    key = base64.b64decode(settings.EMAIL_ENCRYPTION_KEY)
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(
        nonce,
        normalize_email(email).encode("utf-8"),
        b"annotio:user-email:v1",
    )
    payload = nonce + ciphertext
    return "gcm:v1:" + base64.urlsafe_b64encode(payload).decode("ascii")


def decrypt_email(email: str) -> str:
    if not email.startswith("gcm:v1:"):
        raise ValueError("Email ciphertext is missing the GCM v1 envelope")

    try:
        key = base64.b64decode(settings.EMAIL_ENCRYPTION_KEY)
        payload = base64.urlsafe_b64decode(email.removeprefix("gcm:v1:"))
        if len(payload) < 28:
            raise ValueError("Email ciphertext payload is too short")
        nonce, ciphertext = payload[:12], payload[12:]
        plaintext = AESGCM(key).decrypt(
            nonce,
            ciphertext,
            b"annotio:user-email:v1",
        )
        return plaintext.decode("utf-8")
    except (
        InvalidTag,
        UnicodeDecodeError,
        ValueError,
        binascii.Error,
    ):
        raise ValueError("Email ciphertext is invalid")
