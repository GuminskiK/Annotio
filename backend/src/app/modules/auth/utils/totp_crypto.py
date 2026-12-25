from uuid import UUID

from src.app.core.config import settings
from src.app.core.encryption import decode_key, decrypt_text, encrypt_text


def encrypt_totp_secret(secret: str, user_id: UUID) -> str:
    return encrypt_text(
        secret,
        decode_key(settings.TOTP_ENCRYPTION_KEY.get_secret_value()),
        b"annotio:user-totp:v1:" + user_id.bytes,
    )


def decrypt_totp_secret(ciphertext: str, user_id: UUID) -> str:
    return decrypt_text(
        ciphertext,
        decode_key(settings.TOTP_ENCRYPTION_KEY.get_secret_value()),
        b"annotio:user-totp:v1:" + user_id.bytes,
    )
