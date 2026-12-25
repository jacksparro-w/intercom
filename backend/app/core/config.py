from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_ENV), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development", alias="APP_ENV")
    organization_name: str = Field(default="Sagittariuz", alias="ORGANIZATION_NAME")
    default_organization_id: str = "00000000-0000-4000-8000-000000000001"
    allowed_email_domains_raw: str = Field(
        default="sagittariuz.com,sagittariuz.io", alias="ALLOWED_EMAIL_DOMAINS"
    )

    frontend_origin: str = Field(default="http://localhost:3000", alias="FRONTEND_ORIGIN")

    secret_key: str = Field(
        default="dev-only-sagittariuz-connect-secret-key-change-in-production-64bytes",
        alias="SECRET_KEY",
    )
    csrf_secret: str = Field(
        default="dev-only-sagittariuz-connect-csrf-secret-change-in-production",
        alias="CSRF_SECRET",
    )
    session_cookie_name: str = Field(default="sgz_session", alias="SESSION_COOKIE_NAME")
    csrf_cookie_name: str = Field(default="sgz_csrf", alias="CSRF_COOKIE_NAME")
    session_ttl_hours: int = Field(default=168, alias="SESSION_TTL_HOURS")
    cookie_secure: bool = Field(default=False, alias="COOKIE_SECURE")

    database_url: str = Field(
        default="postgresql+asyncpg://sagittariuz:sagittariuz_dev_pw@localhost:5432/sagittariuz_connect",
        alias="DATABASE_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    s3_endpoint_url: str = Field(default="http://localhost:9000", alias="S3_ENDPOINT_URL")
    s3_public_endpoint_url: str = Field(
        default="http://localhost:9000", alias="S3_PUBLIC_ENDPOINT_URL"
    )
    s3_access_key: str = Field(default="sagittariuz_minio", alias="S3_ACCESS_KEY")
    s3_secret_key: str = Field(default="sagittariuz_minio_secret", alias="S3_SECRET_KEY")
    s3_bucket_name: str = Field(default="sagittariuz-private", alias="S3_BUCKET_NAME")
    s3_quarantine_bucket: str = Field(
        default="sagittariuz-quarantine", alias="S3_QUARANTINE_BUCKET"
    )
    s3_region: str = Field(default="us-east-1", alias="S3_REGION")
    s3_presigned_ttl_seconds: int = Field(default=900, alias="S3_PRESIGNED_TTL_SECONDS")
    max_upload_size_mb: int = Field(default=50, alias="MAX_UPLOAD_SIZE_MB")

    clamav_host: str = Field(default="localhost", alias="CLAMAV_HOST")
    clamav_port: int = Field(default=3310, alias="CLAMAV_PORT")
    require_clamav_daemon: bool = Field(default=False, alias="REQUIRE_CLAMAV_DAEMON")

    livekit_url: str = Field(default="http://localhost:7880", alias="LIVEKIT_URL")
    livekit_ws_url: str = Field(default="ws://localhost:7880", alias="LIVEKIT_WS_URL")
    livekit_api_key: str = Field(default="devkey_sagittariuz", alias="LIVEKIT_API_KEY")
    livekit_api_secret: str = Field(
        default="devsecret_sagittariuz_livekit_min_32_chars_key",
        alias="LIVEKIT_API_SECRET",
    )

    vapid_public_key: str = Field(default="", alias="VAPID_PUBLIC_KEY")
    vapid_private_key: str = Field(default="", alias="VAPID_PRIVATE_KEY")
    vapid_subject: str = Field(
        default="mailto:security@sagittariuz.com", alias="VAPID_SUBJECT"
    )

    @property
    def allowed_email_domains(self) -> List[str]:
        return [
            d.strip().lower()
            for d in self.allowed_email_domains_raw.split(",")
            if d.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
