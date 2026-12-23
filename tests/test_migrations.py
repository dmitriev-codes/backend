import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, inspect
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models import Base
from tests.conftest import alembic_config

pytestmark = pytest.mark.integration


def table_names(connection: Connection) -> set[str]:
    return set(inspect(connection).get_table_names())


def check_roundtrip(connection: Connection) -> None:
    config = alembic_config(connection)
    command.downgrade(config, "base")
    assert table_names(connection) <= {"alembic_version"}
    command.upgrade(config, "head")
    assert set(Base.metadata.tables) <= table_names(connection)
    context = MigrationContext.configure(connection, opts={"compare_type": True})
    assert compare_metadata(context, Base.metadata) == []


async def test_migrations_match_models(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(check_roundtrip)
