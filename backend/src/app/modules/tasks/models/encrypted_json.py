import json
from typing import Any

from sqlalchemy import Text
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator

from src.app.core.config import settings
from src.app.core.encryption import decode_key, decrypt_text, encrypt_text


class EncryptedAssignmentJSON(TypeDecorator):
    impl = Text
    cache_ok = True

    def __init__(self, field: str) -> None:
        super().__init__()
        self.field = field

    def process_bind_param(
        self, value: dict[str, Any] | None, dialect: Dialect
    ) -> str | None:
        if value is None:
            return None
        if not isinstance(value, dict):
            raise TypeError("Assignment data must be a JSON object")
        return encrypt_text(
            json.dumps(value, ensure_ascii=False, allow_nan=False),
            decode_key(settings.ASSIGNMENT_ENCRYPTION_KEY.get_secret_value()),
            f"annotio:assignment:{self.field}:v1".encode(),
        )

    def process_result_value(
        self, value: str | None, dialect: Dialect
    ) -> dict[str, Any] | None:
        if value is None:
            return None
        plaintext = decrypt_text(
            value,
            decode_key(settings.ASSIGNMENT_ENCRYPTION_KEY.get_secret_value()),
            f"annotio:assignment:{self.field}:v1".encode(),
        )
        result = json.loads(plaintext)
        if not isinstance(result, dict):
            raise TypeError("Decrypted assignment data must be a JSON object")
        return result
