"""Database utinix_audit: hash-chained, append-only audit events (AD-MO-05, CO-10, I-11)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from testcontainers.community.postgres import PostgresContainer

from tests.db_fixtures import BACKEND_DIR

pytestmark = pytest.mark.integration

AUDIT_INI = BACKEND_DIR / "migrations" / "audit" / "alembic.ini"


def _upgrade(engine: Engine, target: str) -> None:
    config = Config(str(AUDIT_INI))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        if target == "base":
            command.downgrade(config, "base")
        else:
            command.upgrade(config, target)


@pytest.fixture(scope="module")
def audit_engine(pg_container: PostgresContainer, migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text("DROP DATABASE IF EXISTS utinix_audit_test WITH (FORCE)"))
        c.execute(text("CREATE DATABASE utinix_audit_test"))
    url = pg_container.get_connection_url().rsplit("/", 1)[0] + "/utinix_audit_test"
    engine = create_engine(url)
    _upgrade(engine, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def conn(audit_engine: Engine) -> Iterator[Connection]:
    with audit_engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def as_role(conn: Connection, role: str, org: uuid.UUID) -> None:
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org)})


def write(conn: Connection, org: uuid.UUID, action: str = "change_request.applied") -> None:
    conn.execute(
        text("INSERT INTO audit.audit_event (org_id, actor_kind, actor_hmac, action, "
             "object_type, object_id, outcome, details) VALUES (:o, 'user', 'k3J9xQ2mT8vW1zYb', "
             ":a, 'change_request', '42', 'success', '{\"version\": 2}')"),
        {"o": org, "a": action},
    )  # fmt: skip


def verify(conn: Connection, org: uuid.UUID) -> int | None:
    return conn.execute(text("SELECT audit.verify_chain(:o)"), {"o": org}).scalar_one()


def test_events_chain_per_org_and_verify(conn: Connection) -> None:
    org, other = uuid.uuid4(), uuid.uuid4()
    as_role(conn, "utinix_audit_writer", org)
    for _ in range(3):
        write(conn, org)
    as_role(conn, "utinix_audit_writer", other)
    write(conn, other)
    as_role(conn, "utinix_auditor", org)
    seqs = conn.execute(text("SELECT seq FROM audit.audit_event ORDER BY seq")).scalars().all()
    assert seqs == [1, 2, 3]  # the other org's row is invisible
    assert verify(conn, org) is None


def test_writer_cannot_read_change_or_spoof_the_chain(conn: Connection) -> None:
    org = uuid.uuid4()
    as_role(conn, "utinix_audit_writer", org)
    conn.execute(
        text("INSERT INTO audit.audit_event (org_id, actor_kind, action, object_type, outcome, "
             "seq, prev_hash, hash) VALUES (:o, 'system', 'retention.run', 'partition', "
             "'success', 99, 'forged', 'forged')"),
        {"o": org},
    )  # fmt: skip
    for sql in (
        "SELECT count(*) FROM audit.audit_event",
        "UPDATE audit.audit_event SET outcome = 'failure'",
        "SELECT * FROM audit.chain_head",
    ):
        conn.execute(text("SAVEPOINT s"))
        with pytest.raises(ProgrammingError, match="permission denied"):
            conn.execute(text(sql))
        conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    as_role(conn, "utinix_auditor", org)
    assert conn.execute(text("SELECT seq FROM audit.audit_event")).scalar_one() == 1
    assert verify(conn, org) is None  # the trigger overwrote the forged values


def test_writer_cannot_write_for_another_org(conn: Connection) -> None:
    as_role(conn, "utinix_audit_writer", uuid.uuid4())
    with pytest.raises(ProgrammingError, match="row-level security"):
        write(conn, uuid.uuid4())


def test_even_the_owner_cannot_update_delete_or_truncate(conn: Connection) -> None:
    org = uuid.uuid4()
    as_role(conn, "utinix_audit_writer", org)
    write(conn, org)
    conn.execute(text("RESET ROLE"))
    for sql in (
        "UPDATE audit.audit_event SET outcome = 'failure'",
        "DELETE FROM audit.audit_event",
        "TRUNCATE audit.audit_event",
    ):
        conn.execute(text("SAVEPOINT s"))
        with pytest.raises(DBAPIError, match="append-only"):
            conn.execute(text(sql))
        conn.execute(text("ROLLBACK TO SAVEPOINT s"))


def test_tampering_is_found(conn: Connection) -> None:
    """A superuser who disables the triggers can still edit; the chain shows where."""
    org = uuid.uuid4()
    as_role(conn, "utinix_audit_writer", org)
    for _ in range(4):
        write(conn, org)
    conn.execute(text("RESET ROLE"))
    conn.execute(text("SET LOCAL session_replication_role = replica"))  # skips the triggers
    conn.execute(
        text("UPDATE audit.audit_event SET outcome = 'denied' WHERE org_id = :o AND seq = 3"),
        {"o": org},
    )
    conn.execute(text("SET LOCAL session_replication_role = origin"))
    as_role(conn, "utinix_auditor", org)
    assert verify(conn, org) == 3


def test_a_removed_tail_is_found(conn: Connection) -> None:
    org = uuid.uuid4()
    as_role(conn, "utinix_audit_writer", org)
    for _ in range(3):
        write(conn, org)
    conn.execute(text("RESET ROLE"))
    conn.execute(text("SET LOCAL session_replication_role = replica"))
    conn.execute(text("DELETE FROM audit.audit_event WHERE org_id = :o AND seq = 3"), {"o": org})
    conn.execute(text("SET LOCAL session_replication_role = origin"))
    as_role(conn, "utinix_auditor", org)
    assert verify(conn, org) == 3


def test_tool_calls_are_append_only(conn: Connection) -> None:
    org = uuid.uuid4()
    as_role(conn, "utinix_audit_writer", org)
    conn.execute(
        text("INSERT INTO audit.tool_call_audit (org_id, run_id, tool, args_sha256, outcome, "
             "latency_ms) VALUES (:o, :r, 'billing.lookup', :h, 'success', 85)"),
        {"o": org, "r": uuid.uuid4(), "h": "a" * 64},
    )  # fmt: skip
    conn.execute(text("SAVEPOINT s"))
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text("DELETE FROM audit.tool_call_audit"))
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    conn.execute(text("RESET ROLE"))
    with pytest.raises(DBAPIError, match="append-only"):
        conn.execute(text("DELETE FROM audit.tool_call_audit"))


def test_audit_migrations_round_trip(audit_engine: Engine) -> None:
    _upgrade(audit_engine, "base")
    _upgrade(audit_engine, "head")
    with audit_engine.connect() as c:
        assert c.execute(text("SELECT to_regclass('audit.tool_call_audit')")).scalar_one()


def test_auditors_see_and_verify_only_their_own_org(conn: Connection) -> None:
    mine, other = uuid.uuid4(), uuid.uuid4()
    as_role(conn, "utinix_audit_writer", other)
    write(conn, other)
    conn.execute(text("RESET ROLE"))
    as_role(conn, "utinix_auditor", mine)
    heads = conn.execute(text("SELECT count(*) FROM audit.chain_head")).scalar_one()
    assert heads == 0
    with pytest.raises(DBAPIError, match="only for your own org"):
        verify(conn, other)


@pytest.mark.parametrize("shift", ["-31 days", "1 day"])
def test_event_time_stays_near_the_clock(conn: Connection, shift: str) -> None:
    org = uuid.uuid4()
    as_role(conn, "utinix_audit_writer", org)
    with pytest.raises(DBAPIError, match="within the last 30 days"):
        conn.execute(
            text("INSERT INTO audit.audit_event (org_id, at, actor_kind, action, object_type, "
                 "outcome) VALUES (:o, now() + CAST(:shift AS interval), 'system', 'job.ran', "
                 "'job', 'success')"),
            {"o": org, "shift": shift},
        )  # fmt: skip


def test_tool_call_time_stays_near_the_clock(conn: Connection) -> None:
    org = uuid.uuid4()
    as_role(conn, "utinix_audit_writer", org)
    with pytest.raises(DBAPIError, match="within the last 30 days"):
        conn.execute(
            text("INSERT INTO audit.tool_call_audit (org_id, at, run_id, tool, args_sha256, "
                 "outcome, latency_ms) VALUES (:o, now() - interval '1 year', :r, 'search.docs', "
                 ":h, 'success', 5)"),
            {"o": org, "r": uuid.uuid4(), "h": "0" * 64},
        )  # fmt: skip
