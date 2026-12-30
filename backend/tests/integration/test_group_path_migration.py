"""Migration 0031 on a database whose groups still have bare names: nobody loses them (#83)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import cast

import psycopg
import pytest
from alembic import command
from sqlalchemy import Engine, create_engine, text
from testcontainers.community.postgres import PostgresContainer

from tests.db_fixtures import alembic_config
from utinix_synth.hrms.sync import IdentityPlan, _write_access  # pyright: ignore[reportPrivateUsage]
from utinix_synth.world import World
from utinix_synth.world.config import ORG_ID

pytestmark = pytest.mark.integration

BEFORE, AFTER = "0030_gateway_request_cost", "0031_group_paths"


@pytest.fixture
def old(pg_container: PostgresContainer, migrated_engine: Engine) -> Iterator[Engine]:
    """A database one migration behind."""
    admin = migrated_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    admin.execute(text("DROP DATABASE IF EXISTS group_paths WITH (FORCE)"))
    admin.execute(text("CREATE DATABASE group_paths"))
    engine = create_engine(pg_container.get_connection_url().rsplit("/", 1)[0] + "/group_paths")
    try:
        migrate(engine, BEFORE)
        yield engine
    finally:
        engine.dispose()
        admin.execute(text("DROP DATABASE IF EXISTS group_paths WITH (FORCE)"))
        admin.close()


def migrate(engine: Engine, target: str, *, down: bool = False) -> None:
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        (command.downgrade if down else command.upgrade)(config, target)


def add(engine: Engine, org: uuid.UUID, groups: dict[str, str | None]) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO identity.org (id, name, slug) VALUES (:o, 'DISCOM', :s) "
                "ON CONFLICT DO NOTHING"
            ),
            {"o": org, "s": f"org-{org.hex[:8]}"},
        )
        for name, external in groups.items():
            conn.execute(
                text(
                    "INSERT INTO identity.user_group (org_id, name, source, external_id) "
                    "VALUES (:o, :n, CASE WHEN CAST(:e AS text) IS NULL THEN 'local' "
                    "ELSE 'idp' END, :e)"
                ),
                {"o": org, "n": name, "e": external},
            )


def paths(engine: Engine) -> dict[str, str | None]:
    with engine.begin() as conn:
        rows = conn.execute(text("SELECT name, external_id FROM identity.user_group"))
        return {row.name: row.external_id for row in rows}


def groups_after_sign_in(engine: Engine, org: uuid.UUID, claims: list[str]) -> list[str]:
    session = uuid.uuid4().bytes * 2
    with engine.begin() as conn:
        conn.execute(
            text(
                "SELECT identity.sign_in(:o, 'KP00001', 'A', NULL, :g, :s, :s, "
                "now() + interval '1 hour', interval '5 minutes')"
            ),
            {"o": org, "g": claims, "s": session},
        )
        return list(
            conn.execute(
                text("SELECT groups FROM identity.resolve_session(:s)"), {"s": session}
            ).scalar_one()
        )


def test_existing_groups_become_paths_and_go_back(old: Engine) -> None:
    org = uuid.uuid4()
    add(old, org, {"hr": "hr", "north-billing": "/north/billing", "pilot": None})
    assert groups_after_sign_in(old, org, ["hr"]) == ["hr"]

    migrate(old, AFTER)
    assert paths(old) == {"hr": "/hr", "north-billing": "/north/billing", "pilot": None}
    assert groups_after_sign_in(old, org, ["hr"]) == ["hr"]  # Keystone today
    assert groups_after_sign_in(old, org, ["/hr"]) == ["hr"]  # Keystone sending paths
    with old.begin() as conn:
        assert conn.execute(
            text(
                "SELECT relforcerowsecurity FROM pg_class "
                "WHERE oid = 'identity.user_group'::regclass"
            )
        ).scalar_one(), "row-level security is forced again"

    migrate(old, BEFORE, down=True)
    assert paths(old) == {"hr": "hr", "north-billing": "/north/billing", "pilot": None}
    assert groups_after_sign_in(old, org, ["hr"]) == ["hr"]
    migrate(old, AFTER)  # and it applies again


def test_the_hr_sync_writes_paths_and_repairs_bare_ones(old: Engine) -> None:
    migrate(old, AFTER)
    add(old, ORG_ID, {"hr": "hr", "finance": None})  # hr: a row an older sync wrote

    def uid(*parts: str) -> uuid.UUID:
        return uuid.uuid5(ORG_ID, ":".join(parts))

    world = cast(World, SimpleNamespace(config=SimpleNamespace(uid=uid)))
    plan = IdentityPlan((), (), ("hr", "all-staff", "finance"), frozenset(), frozenset())
    url = old.url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(url) as conn:
        _write_access(conn, world, plan)
        _write_access(conn, world, plan)
    # A local group keeps its own identity even when the directory has one of the same name.
    assert paths(old) == {"hr": "/hr", "all-staff": "/all-staff", "finance": None}
