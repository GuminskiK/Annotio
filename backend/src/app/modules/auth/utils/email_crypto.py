import hashlib
import hmac

from src.app.core.config import settings
from src.app.core.encryption import decode_key, decrypt_text, encrypt_text


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_email_blind_index(email: str) -> str:
    normalized = normalize_email(email).encode("utf-8")
    key = settings.EMAIL_BLIND_INDEX_KEY.encode("utf-8")
    return hmac.new(key, normalized, hashlib.sha256).hexdigest()


def encrypt_email(email: str) -> str:
    return encrypt_text(
        normalize_email(email),
        decode_key(settings.EMAIL_ENCRYPTION_KEY),
        b"annotio:user-email:v1",
    )


def decrypt_email(email: str) -> str:
    return decrypt_text(
        email,
        decode_key(settings.EMAIL_ENCRYPTION_KEY),
        b"annotio:user-email:v1",
    )
