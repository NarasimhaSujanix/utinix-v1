"""Every migration downgrades cleanly: head -> base -> head on a scratch database.

Rollback is the escape hatch for a bad deploy; a downgrade that fails (wrong drop order, a
missing policy drop) is found here, not during an incident.
"""

from __future__ import annotations

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from testcontainers.community.postgres import PostgresContainer

from tests.db_fixtures import alembic_config

pytestmark = pytest.mark.integration


def _migrate(url: str, *steps: str) -> None:
    engine = create_engine(url)
    try:
        for target in steps:
            config: Config = alembic_config()
            with engine.begin() as connection:
                config.attributes["connection"] = connection
                if target == "base":
                    command.downgrade(config, "base")
                else:
                    command.upgrade(config, target)
    finally:
        engine.dispose()


def test_head_to_base_and_back(pg_container: PostgresContainer, migrated_engine: Engine) -> None:
    with migrated_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text("DROP DATABASE IF EXISTS round_trip"))
        c.execute(text("CREATE DATABASE round_trip"))
    url = pg_container.get_connection_url().rsplit("/", 1)[0] + "/round_trip"
    try:
        _migrate(url, "head", "base", "head")
        engine = create_engine(url)
        with engine.connect() as c:
            schemas = set(
                c.execute(text("SELECT nspname FROM pg_namespace WHERE nspname !~ '^pg_'"))
                .scalars()
                .all()
            )
        engine.dispose()
        expected = {"knowledge", "retrieval", "ops", "identity", "storage", "conversation"}
        expected |= {"governance", "gateway", "assistant"}
        assert expected <= schemas
    finally:
        with migrated_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text("DROP DATABASE IF EXISTS round_trip WITH (FORCE)"))
