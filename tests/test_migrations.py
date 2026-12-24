import importlib
import json

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, inspect, text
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


def payload_profile(connection: Connection) -> dict[str, str]:
    profile: dict[str, str] = connection.execute(
        text("SELECT payload -> 'profile' FROM content_versions WHERE number = 999")
    ).scalar_one()
    return profile


def check_cv_updated_at(connection: Connection) -> None:
    rename = importlib.import_module(
        "migrations.versions.20261224_5b0e9c2d7f41_cv_updated_at"
    )
    config = alembic_config(connection)
    command.downgrade(config, rename.down_revision)
    connection.execute(
        text("INSERT INTO content_versions (number, payload) VALUES (999, :payload)"),
        {"payload": json.dumps({"profile": {"name": "Д", rename.OLD: "2026-12-22"}})},
    )
    try:
        command.upgrade(config, "head")
        assert payload_profile(connection) == {
            "name": "Д",
            "cv_updated_at": "2026-12-22",
        }
        command.downgrade(config, rename.down_revision)
        assert payload_profile(connection) == {"name": "Д", rename.OLD: "2026-12-22"}
    finally:
        connection.execute(text("DELETE FROM content_versions WHERE number = 999"))
        command.upgrade(config, "head")


async def test_cv_updated_at_renamed_in_versions(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(check_cv_updated_at)
