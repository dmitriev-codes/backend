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


@lru_cache
def get_settings() -> Settings:
    return Settings()
