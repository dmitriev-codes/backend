from pathlib import Path

import pytest
from pydantic import ValidationError

from app.settings import Settings


def test_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:password@db/test")
    monkeypatch.setenv("REDIS_URL", "redis://cache:6379/1")
    monkeypatch.setenv("SITE_URL", "https://example.org")
    settings = Settings()
    assert settings.database_url.hosts()[0]["host"] == "db"
    assert settings.redis_url.host == "cache"
    assert str(settings.site_url) == "https://example.org/"


def test_missing_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("DATABASE_URL", "REDIS_URL", "SITE_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError):
        Settings()
