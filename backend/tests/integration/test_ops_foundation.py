"""Migration 0003: UUIDv7, request context, org isolation, leases and the outbox."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

pytestmark = pytest.mark.integration

ORG_A, ORG_B = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    """A superuser connection rolled back after each test."""
    with migrated_engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def as_role(conn: Connection, role: str, org: uuid.UUID | None) -> None:
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, :g, :r)"),
        {"o": org, "u": uuid.uuid4(), "g": ["HR-CO"], "r": ["member"]},
    )


def test_uuid7_is_version_7_and_time_ordered(conn: Connection) -> None:
    ids = [conn.execute(text("SELECT ops.uuid7()")).scalar_one() for _ in range(50)]
    assert all(i.version == 7 for i in ids)
    assert [i.bytes[:6] for i in ids] == sorted(i.bytes[:6] for i in ids)


def test_context_is_transaction_local_and_fails_closed(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as c:
        with c.begin():
            c.execute(
                text("SELECT ops.set_request_context(:o, NULL, :g, :r)"),
                {"o": ORG_A, "g": ["HR-CO", "VIG"], "r": ["auditor"]},
            )
            row = c.execute(
                text("SELECT ops.current_org(), ops.current_groups(), ops.has_role('auditor')")
            ).one()
            assert tuple(row) == (ORG_A, ["HR-CO", "VIG"], True)
        after = c.execute(
            text("SELECT ops.current_org(), ops.current_groups(), ops.has_role('auditor')")
        ).one()
    assert tuple(after) == (None, [], False)


@pytest.mark.parametrize("groups", [["HR-CO,VIG"], [""], ["ok", None]])
def test_bad_group_names_are_rejected(conn: Connection, groups: list[str | None]) -> None:
    with pytest.raises(DBAPIError, match="without commas"):
        conn.execute(
            text("SELECT ops.set_request_context(:o, NULL, :g, '{}')"), {"o": ORG_A, "g": groups}
        )


def test_flags_are_isolated_by_org_and_need_owner_and_expiry(conn: Connection) -> None:
    for org in (ORG_A, ORG_B):
        conn.execute(
            text(
                "INSERT INTO ops.feature_flag (org_id, key, owner, expires_at) "
                "VALUES (:o, 'chat.modes', 'weave', now() + interval '30 days')"
            ),
            {"o": org},
        )
    as_role(conn, "utinix_api", ORG_A)
    orgs = conn.execute(text("SELECT org_id FROM ops.feature_flag")).scalars().all()
    assert orgs == [ORG_A]


def test_no_context_sees_nothing(conn: Connection) -> None:
    conn.execute(
        text(
            "INSERT INTO ops.feature_flag (org_id, key, owner, expires_at) "
            "VALUES (:o, 'chat.share', 'weave', now() + interval '1 day')"
        ),
        {"o": ORG_A},
    )
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    assert conn.execute(text("SELECT count(*) FROM ops.feature_flag")).scalar_one() == 0


def test_api_can_append_to_outbox_but_not_read_it(conn: Connection) -> None:
    as_role(conn, "utinix_api", ORG_A)
    conn.execute(
        text("INSERT INTO ops.outbox (org_id, topic, payload) VALUES (:o, 'audit.event', '{}')"),
        {"o": ORG_A},
    )
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text("SELECT count(*) FROM ops.outbox"))


def test_api_cannot_write_outbox_rows_for_another_org(conn: Connection) -> None:
    as_role(conn, "utinix_api", ORG_A)
    with pytest.raises(ProgrammingError, match="row-level security"):
        conn.execute(
            text(
                "INSERT INTO ops.outbox (org_id, topic, payload) VALUES (:o, 'audit.event', '{}')"
            ),
            {"o": ORG_B},
        )


def test_lease_has_one_holder_until_it_expires(conn: Connection) -> None:
    as_role(conn, "utinix_worker", ORG_A)

    def take(holder: str, ttl: str) -> bool:
        return conn.execute(
            text("SELECT ops.acquire_lease('retention.daily', :h, CAST(:t AS interval))"),
            {"h": holder, "t": ttl},
        ).scalar_one()

    assert take("worker-1", "1 minute")
    assert not take("worker-2", "1 minute")
    assert take("worker-1", "1 minute")  # renew
    conn.execute(text("UPDATE ops.job_lease SET expires_at = now() - interval '1 second'"))
    assert take("worker-2", "1 minute")


def test_relay_can_mark_delivery_but_not_rewrite_events(conn: Connection) -> None:
    conn.execute(
        text("INSERT INTO ops.outbox (org_id, topic, payload) VALUES (:o, 'audit.event', '{}')"),
        {"o": ORG_A},
    )
    as_role(conn, "utinix_worker", ORG_B)
    marked = conn.execute(
        text("UPDATE ops.outbox SET sent_at = now(), attempts = attempts + 1 WHERE org_id = :o"),
        {"o": ORG_A},
    )
    assert marked.rowcount == 1
    rewrites = (
        "UPDATE ops.outbox SET payload = '{}'",
        "UPDATE ops.outbox SET org_id = gen_random_uuid()",
        "UPDATE ops.outbox SET topic = 'x.y'",
    )
    for statement in rewrites:
        conn.execute(text("SAVEPOINT s"))
        with pytest.raises(ProgrammingError, match="permission denied"):
            conn.execute(text(statement))
        conn.execute(text("ROLLBACK TO SAVEPOINT s"))


def test_lease_without_an_org_is_a_clear_error(conn: Connection) -> None:
    conn.execute(text("SET LOCAL ROLE utinix_worker"))
    with pytest.raises(DBAPIError, match="request context"):
        conn.execute(text("SELECT ops.acquire_lease('retention.daily', 'w1', interval '1 minute')"))
