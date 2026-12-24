from functools import lru_cache

from pydantic import HttpUrl, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: PostgresDsn
    redis_url: RedisDsn
    site_url: HttpUrl
    root_path: str = ""
    content_cache_ttl: int = 3600
    admin_username: str | None = None
    admin_password_hash: SecretStr | None = None
    admin_secret_key: SecretStr | None = None
    celery_broker_url: SecretStr | None = None
    s3_endpoint_url: str | None = None
    s3_bucket: str = "cv-pdf"
    s3_region: str = "us-east-1"
    s3_access_key_id: SecretStr | None = None
    s3_secret_access_key: SecretStr | None = None
    pdf_job_ttl: int = 3600


@lru_cache
def get_settings() -> Settings:
    return Settings()
