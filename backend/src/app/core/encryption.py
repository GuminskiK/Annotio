import base64
import binascii
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "gcm:v1:"


def decode_key(value: str) -> bytes:
    try:
        key = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Encryption key must be valid base64") from exc
    if len(key) != 32:
        raise ValueError("Encryption key must decode to 32 bytes")
    return key


def encrypt_text(value: str, key: bytes, associated_data: bytes) -> str:
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(nonce, value.encode("utf-8"), associated_data)
    return PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_text(value: str, key: bytes, associated_data: bytes) -> str:
    if not value.startswith(PREFIX):
        raise ValueError("Ciphertext is missing the GCM v1 envelope")
    try:
        payload = base64.b64decode(
            value.removeprefix(PREFIX), altchars=b"-_", validate=True
        )
        if len(payload) < 28:
            raise ValueError("Ciphertext payload is too short")
        return (
            AESGCM(key)
            .decrypt(payload[:12], payload[12:], associated_data)
            .decode("utf-8")
        )
    except (InvalidTag, UnicodeDecodeError, ValueError, binascii.Error) as exc:
        raise ValueError("Ciphertext is invalid") from exc
