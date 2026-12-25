from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.app.core.encryption import decode_key


class Settings(BaseSettings):
    SECRET_KEY: str = "your-secret-key"
    EMAIL_ENCRYPTION_KEY: str = "OS8bAI3TaR37pBvUbCGRaZkc0ynFo29VcoMJBgOmF/Q="
    ASSIGNMENT_ENCRYPTION_KEY: SecretStr
    TOTP_ENCRYPTION_KEY: SecretStr
    EMAIL_BLIND_INDEX_KEY: str = "d29fcb7dd45e89f81e2f1b7f653534f3267bf2cb7d6e1acaaf1a7eb391137254"
    ALGORITHM: str = "HS256"
    ADMIN_USERNAME: str = "admin123"
    ADMIN_PASSWORD: str = "changeme"
    COMPOSE_PROJECT_NAME: str = "annotio"
    LOGIN_RATE_LIMIT: str = "5/minute"
    REGISTRATION_RATE_LIMIT: str = "5/minute"
    PASSWORD_RESET_REQUEST_RATE_LIMIT: str = "3/minute"
    PASSWORD_RESET_RATE_LIMIT: str = "5/minute"
    LOGIN_DELAY_SECONDS: float = Field(default=1, ge=0)
    MFA_PENDING_TTL_SECONDS: int = Field(default=300, gt=0)

    # Session settings
    SESSION_COOKIE_NAME: str = "session_id"
    SESSION_TTL: int = 3600  # seconds
    SESSION_REMEMBER_TTL: int = 60 * 60 * 24 * 30  # 30 days
    SESSION_SAME_SITE: Literal['lax', 'strict', 'none'] = "lax"
    SESSION_HTTP_ONLY: bool = True
    SESSION_SECURE: bool = True

    MAIL_USERNAME: str | None = None
    MAIL_PASSWORD: str | None = None
    MAIL_FROM: str = "noreply@localhost.com"
    MAIL_PORT: int = 1025
    MAIL_SERVER: str = "localhost"
    MAIL_STARTTLS: bool = True
    MAIL_SSL_TLS: bool = False
    MAIL_VALIDATE_CERTS: bool = True
    FRONTEND_URL: str = "http://localhost:3000"
    CORS_ORIGINS: str = "http://localhost,http://localhost:3000,https://localhost,https://localhost:3000,http://localhost:8080"

    DATABASE_URL: str = "sqlite+aiosqlite:///./test.db"
    REDIS_URL: str = "redis://localhost:6379/0"

    MINIO_ENDPOINT: str = "seaweedfs:8333"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET: str = "annotio"
    MINIO_SECURE: bool = False
    MINIO_REGION: str = "us-east-1"
    S3_PUBLIC_ENDPOINT_URL: str = "https://localhost/s3"

    APP_NAME: str = "Annotio"

    DUMMY_HASH: str = "$argon2id$v=19$m=65536,t=2,p=2$Wm9uZQ$Wm9uZQ"
    ACTIVATE_TOKEN_EXPIRE_DAYS: int = 7
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 60

    MAX_PAYMENT_OPERATION_AMOUNT: Decimal = Field(
        default=Decimal("200.00"),
        gt=0,
        decimal_places=2,
    )
    STRIPE_CONNECT_ENABLED: bool = False
    MANUAL_PAYMENT_TEST_MODE: bool = False
    STRIPE_SECRET_KEY: SecretStr = SecretStr("")
    STRIPE_WEBHOOK_SECRET: SecretStr = SecretStr("")
    STRIPE_CONNECT_WEBHOOK_SECRET: SecretStr = SecretStr("")
    STRIPE_API_VERSION: str = "2026-11-18.endive"
    STRIPE_RECONCILIATION_INTERVAL_SECONDS: int = Field(default=60, gt=0)
    STRIPE_RECONCILIATION_MIN_AGE_MINUTES: int = Field(default=2, ge=0)
    STRIPE_REQUEST_TIMEOUT_SECONDS: int = Field(default=20, gt=0)
    STRIPE_CLOSURE_RETRY_HOURS: int = Field(default=6, gt=0)
    STRIPE_CLOSURE_WAIT_ALERT_DAYS: int = Field(default=7, gt=0)
    STRIPE_CLOSURE_FAILURE_ALERT_COUNT: int = Field(default=3, gt=0)

    MIN_REWARD_AMOUNT: int = 0
    MIN_TASK_TIME_LIMIT_MINUTES: int = 1
    MAX_UPLOAD_FILE_SIZE_BYTES: int = Field(default=5 * 1024 * 1024 * 1024, gt=0)
    MAX_TASK_UPLOAD_FILES: int = Field(default=100, gt=0)
    MAX_TASK_RESOURCE_SIZE_BYTES: int = Field(default=20 * 1024 * 1024 * 1024, gt=0)
    MAX_ASSIGNMENT_RESPONSE_SIZE_BYTES: int = Field(
        default=5 * 1024 * 1024 * 1024,
        gt=0,
    )
    S3_MULTIPART_PART_SIZE_BYTES: int = Field(default=16 * 1024 * 1024, ge=5 * 1024 * 1024)
    S3_PRESIGNED_URL_TTL_SECONDS: int = Field(default=3600, gt=0, le=604800)
    UPLOAD_SESSION_TTL_HOURS: int = Field(default=24, gt=0)
    UPLOAD_CLEANUP_INTERVAL_SECONDS: int = Field(default=3600, gt=0)
    UPLOAD_CLEANUP_BATCH_SIZE: int = Field(default=100, gt=0)
    EXPORT_WORKER_INTERVAL_SECONDS: int = Field(default=5, gt=0)

    MIN_RANKING_TASK_NUMBER: int = 10
    MAX_REJECTION_RATE: float = 0.4
    AUTO_ACCEPT_DELAY_HOURS: int = Field(default=48, ge=0)
    MAX_AUTO_ACCEPT_DELAY_HOURS: int = Field(default=168, ge=0)
    REJECTION_APPEAL_HOURS: int = 48
    QUALITY_WORKER_INTERVAL_SECONDS: int = 60
    TASK_RETENTION_DAYS: int = Field(default=30, ge=0)
    ACCOUNT_ANONYMIZATION_DELAY_DAYS: int = Field(default=7, ge=0)
    PRIVACY_WORKER_INTERVAL_SECONDS: int = Field(default=3600, gt=0)
    PRIVACY_JOB_LOG_RETENTION_DAYS: int = Field(default=90, gt=0)

    @field_validator("CORS_ORIGINS")
    @classmethod
    def validate_cors_origins(cls, value: str) -> str:
        origins = [origin.strip() for origin in value.split(",") if origin.strip()]
        if "*" in origins:
            raise ValueError("CORS_ORIGINS must contain explicit origins, not '*'.")
        return value

    @field_validator("ASSIGNMENT_ENCRYPTION_KEY")
    @classmethod
    def validate_assignment_encryption_key(cls, value: SecretStr) -> SecretStr:
        try:
            decode_key(value.get_secret_value())
        except ValueError as exc:
            raise ValueError(f"ASSIGNMENT_ENCRYPTION_KEY: {exc}") from exc
        return value

    @field_validator("TOTP_ENCRYPTION_KEY")
    @classmethod
    def validate_totp_encryption_key(cls, value: SecretStr) -> SecretStr:
        try:
            decode_key(value.get_secret_value())
        except ValueError as exc:
            raise ValueError(f"TOTP_ENCRYPTION_KEY: {exc}") from exc
        return value

    @property
    def allowed_origins(self) -> list[str]:
        origins = [origin.strip().rstrip("/") for origin in self.CORS_ORIGINS.split(",") if origin.strip()]
        frontend = urlsplit(self.FRONTEND_URL)
        if frontend.scheme and frontend.netloc:
            frontend_origin = f"{frontend.scheme}://{frontend.netloc}".rstrip("/")
            if frontend_origin not in origins:
                origins.append(frontend_origin)
        return origins

    @model_validator(mode="after")
    def validate_stripe_settings(self):
        totp_key = decode_key(self.TOTP_ENCRYPTION_KEY.get_secret_value())
        if totp_key == decode_key(self.ASSIGNMENT_ENCRYPTION_KEY.get_secret_value()):
            raise ValueError("TOTP_ENCRYPTION_KEY must differ from ASSIGNMENT_ENCRYPTION_KEY")
        if self.EMAIL_ENCRYPTION_KEY and totp_key == decode_key(self.EMAIL_ENCRYPTION_KEY):
            raise ValueError("TOTP_ENCRYPTION_KEY must differ from EMAIL_ENCRYPTION_KEY")
        if self.EMAIL_ENCRYPTION_KEY and decode_key(
            self.ASSIGNMENT_ENCRYPTION_KEY.get_secret_value()
        ) == decode_key(self.EMAIL_ENCRYPTION_KEY):
            raise ValueError("ASSIGNMENT_ENCRYPTION_KEY must differ from EMAIL_ENCRYPTION_KEY")
        if self.AUTO_ACCEPT_DELAY_HOURS > self.MAX_AUTO_ACCEPT_DELAY_HOURS:
            raise ValueError(
                "AUTO_ACCEPT_DELAY_HOURS cannot exceed MAX_AUTO_ACCEPT_DELAY_HOURS"
            )
        if self.EMAIL_ENCRYPTION_KEY:
            try:
                import base64

                email_key = base64.b64decode(self.EMAIL_ENCRYPTION_KEY)
            except Exception as exc:
                raise ValueError("EMAIL_ENCRYPTION_KEY must be valid base64") from exc
            if len(email_key) != 32:
                raise ValueError("EMAIL_ENCRYPTION_KEY must decode to 32 bytes")
        if self.STRIPE_CONNECT_ENABLED:
            if self.MANUAL_PAYMENT_TEST_MODE:
                raise ValueError("Manual test payments cannot be enabled together with Stripe")
            if not self.STRIPE_SECRET_KEY.get_secret_value().startswith("sk_test_"):
                raise ValueError("Stripe Connect is currently restricted to test-mode API keys")
            if not self.STRIPE_WEBHOOK_SECRET.get_secret_value():
                raise ValueError("STRIPE_WEBHOOK_SECRET is required when Stripe Connect is enabled")
            if not self.STRIPE_CONNECT_WEBHOOK_SECRET.get_secret_value():
                raise ValueError("STRIPE_CONNECT_WEBHOOK_SECRET is required when Stripe Connect is enabled")
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

settings = Settings()
