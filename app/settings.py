from functools import lru_cache

from pydantic import HttpUrl, PostgresDsn, RedisDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: PostgresDsn
    redis_url: RedisDsn
    site_url: HttpUrl
    root_path: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
