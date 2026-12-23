import asyncio
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from typing import Protocol

import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from starlette.testclient import TestClient

from app.admin.auth import hash_password
from app.admin.main import create_app
from app.models import Base, Profile
from app.settings import Settings

USERNAME = "danil"
PASSWORD = "correct horse battery"
REDIS_DB = 15


async def _recreate_database(base_url: str, name: str) -> None:
    engine = create_async_engine(base_url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()


async def _reset_schema(url: str) -> None:
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    await engine.dispose()


async def _flush_redis(url: str) -> None:
    redis = Redis.from_url(url)
    await redis.flushdb()
    await redis.aclose()


@pytest.fixture(scope="session")
def database_url() -> str:
    """Отдельная база для тестов админки, чтобы не мешать остальным тестам."""
    base = make_url(str(Settings().database_url))
    name = f"{base.database}_admin"
    asyncio.run(_recreate_database(base.render_as_string(hide_password=False), name))
    return base.set(database=name).render_as_string(hide_password=False)


@pytest.fixture
def settings(database_url: str) -> Settings:
    base = Settings()
    redis_url = (
        f"redis://{base.redis_url.host}:{base.redis_url.port or 6379}/{REDIS_DB}"
    )
    asyncio.run(_reset_schema(database_url))
    asyncio.run(_flush_redis(redis_url))
    return base.model_copy(
        update={
            "database_url": database_url,
            "redis_url": redis_url,
            "admin_username": USERNAME,
            "admin_password_hash": SecretStr(hash_password(PASSWORD, iterations=1000)),
            "admin_secret_key": SecretStr("test-secret-key-" + "x" * 32),
        }
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), follow_redirects=False) as client:
        yield client


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    response = client.post(
        "/admin/login", data={"username": USERNAME, "password": PASSWORD}
    )
    assert response.status_code == 302
    return client


class InSession(Protocol):
    def __call__[T](self, action: Callable[[AsyncSession], Awaitable[T]]) -> T: ...


@pytest.fixture
def in_session(settings: Settings) -> InSession:
    """Выполнить действие с базой тестов админки в отдельной сессии."""

    def call[T](action: Callable[[AsyncSession], Awaitable[T]]) -> T:
        async def run() -> T:
            engine = create_async_engine(str(settings.database_url))
            try:
                async with AsyncSession(engine, expire_on_commit=False) as session:
                    return await action(session)
            finally:
                await engine.dispose()

        return asyncio.run(run())

    return call


@pytest.fixture
def profile(in_session: InSession) -> None:
    async def add(session: AsyncSession) -> None:
        session.add(
            Profile(
                id=1,
                name="Данил",
                position="Python-разработчик",
                nickname="dmitriev",
                resume_updated_at=datetime(2026, 12, 22, 21, 20, tzinfo=UTC),
            )
        )
        await session.commit()

    in_session(add)
