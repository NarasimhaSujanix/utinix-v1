"""Migration 0019 (#306): Weave's replay buffer and workflow log, probed with raw SQL as each
runtime role, so RLS, checks, grants and the reapers are proven without an adapter (leak probe)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

pytestmark = pytest.mark.integration

ORG, OTHER_ORG = uuid.uuid4(), uuid.uuid4()
ALICE, BOB = uuid.uuid4(), uuid.uuid4()
EVENT = ("INSERT INTO conversation.message_event "
         "(message_id, seq, org_id, user_id, chat_id, event_type, payload) "
         "VALUES (:m, :s, :o, :u, :c, :t, CAST(:p AS jsonb))")  # fmt: skip
STEP = ("INSERT INTO conversation.workflow_step "
        "(workflow_id, step_key, org_id, user_id, step_type, payload) "
        "VALUES (:w, :k, :o, :u, :t, CAST(:p AS jsonb)) ON CONFLICT DO NOTHING")  # fmt: skip
MESSAGE = uuid.uuid4()  # the id the SSE events carry
BODY = json.dumps({"type": "text.delta", "text": "Leave is 182 days"})


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        c.execute(text("SET LOCAL ROLE utinix_api"))
        yield c
        tx.rollback()


def as_user(conn: Connection, user: uuid.UUID | None, org: uuid.UUID = ORG,
            role: str = "utinix_api") -> None:  # fmt: skip
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
        {"o": org, "u": user, "r": ["platform_admin", "security_admin", "auditor"]},
    )


def new_chat(conn: Connection, user: uuid.UUID) -> uuid.UUID:
    return conn.execute(
        text("INSERT INTO conversation.chat (org_id, user_id) VALUES (:o, :u) RETURNING id"),
        {"o": ORG, "u": user},
    ).scalar_one()


def add_event(conn: Connection, chat: uuid.UUID, seq: int, *, user: uuid.UUID = ALICE,
              event: tuple[str, str] = ("text.delta", BODY)) -> None:  # fmt: skip
    """An event of the chat's one streaming answer (MESSAGE): its type and JSON body."""
    conn.execute(text(EVENT), {"m": MESSAGE, "s": seq, "o": ORG, "u": user, "c": chat,
                               "t": event[0], "p": event[1]})  # fmt: skip


def add_step(conn: Connection, workflow: uuid.UUID, key: str, user: uuid.UUID = ALICE,
             kind: str = "retrieve") -> int:  # fmt: skip
    return conn.execute(text(STEP), {"w": workflow, "k": key, "o": ORG, "u": user, "t": kind,
                                     "p": '{"chunks": 3}'}).rowcount  # fmt: skip


COUNT = {t: text(f"SELECT count(*) FROM conversation.{t}")  # noqa: S608 - fixed names
         for t in ("message_event", "workflow_step")}  # fmt: skip


def count(conn: Connection, table: str) -> int:
    return conn.execute(COUNT[table]).scalar_one()


type Seeded = tuple[uuid.UUID, uuid.UUID]  # Alice's chat, her workflow


@pytest.fixture
def seeded(conn: Connection) -> Seeded:
    """Alice's chat with two replay events and two workflow steps."""
    as_user(conn, ALICE)
    chat, workflow = new_chat(conn, ALICE), uuid.uuid4()
    add_event(conn, chat, 0, event=("message.started", '{"type": "message.started"}'))
    add_event(conn, chat, 1)
    add_step(conn, workflow, "classify", kind="classify")
    add_step(conn, workflow, "retrieve")
    return chat, workflow


@pytest.mark.leak
@pytest.mark.parametrize(
    ("who", "org", "role"),
    [
        (BOB, ORG, "utinix_api"),  # same org, another person, every admin role
        (ALICE, OTHER_ORG, "utinix_api"),  # Alice's id under another org
        (None, ORG, "utinix_api"),  # no person
        (None, ORG, "utinix_worker"),  # the worker has no grant at all
    ],
)
def test_nobody_else_reads_a_persons_events_or_steps(
    conn: Connection, seeded: Seeded, who: uuid.UUID | None,
    org: uuid.UUID, role: str,
) -> None:  # fmt: skip
    as_user(conn, ALICE)
    assert (count(conn, "message_event"), count(conn, "workflow_step")) == (2, 2)
    as_user(conn, who, org, role)
    for table in ("message_event", "workflow_step"):
        if role == "utinix_worker":
            with pytest.raises(ProgrammingError, match="permission denied"), conn.begin_nested():
                count(conn, table)
            continue
        seen = count(conn, table)
        assert seen == 0, f"{role} as {who} in {org} saw {seen} rows of {table}"


def test_events_only_into_your_own_live_chat(conn: Connection) -> None:
    as_user(conn, ALICE)
    chat = new_chat(conn, ALICE)
    as_user(conn, BOB)
    with pytest.raises(ProgrammingError, match="row-level security"):
        add_event(conn, chat, 0, user=BOB)  # Bob into Alice's chat


def test_a_deleted_chats_events_are_gone(conn: Connection, seeded: Seeded) -> None:
    chat, _ = seeded
    gone = text("UPDATE conversation.chat SET deleted_at = now() WHERE id = :c")
    conn.execute(gone, {"c": chat})
    assert count(conn, "message_event") == 0
    with pytest.raises(ProgrammingError, match="row-level security"):
        add_event(conn, chat, 7)


def test_append_only_and_server_clock(conn: Connection, seeded: Seeded) -> None:
    backdated = (
        "INSERT INTO conversation.workflow_step (workflow_id, step_key, org_id, user_id, "
        "step_type, payload, created_at) VALUES (gen_random_uuid(), 'x', :o, :u, 'verify', "
        "'{}', now() + interval '1 year')"
    )
    for sql in (
        "UPDATE conversation.message_event SET payload = '{}'",
        "DELETE FROM conversation.message_event",
        "UPDATE conversation.workflow_step SET payload = '{}'",
        "DELETE FROM conversation.workflow_step",
        backdated,
    ):
        with pytest.raises(ProgrammingError, match="permission denied"), conn.begin_nested():
            conn.execute(text(sql), {"o": ORG, "u": ALICE})


def test_a_retried_step_is_a_no_op(conn: Connection, seeded: Seeded) -> None:
    _, workflow = seeded
    assert add_step(conn, workflow, "retrieve") == 0
    assert count(conn, "workflow_step") == 2


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("text.changed", BODY),  # not one of the twelve SSE types
        ("text.delta", "[1, 2]"),  # not an object
        ("text.delta", json.dumps({"text": "x" * 70000})),  # over 64 KiB
    ],
)
def test_events_outside_the_rules_are_refused(conn: Connection, kind: str, body: str) -> None:
    as_user(conn, ALICE)
    chat = new_chat(conn, ALICE)
    with pytest.raises(DBAPIError, match="check constraint"):
        add_event(conn, chat, 9, event=(kind, body))


@pytest.mark.parametrize(("key", "kind"), [("Has Space", "verify"), ("", "verify"),
                                            ("ok", "summarise")])  # fmt: skip
def test_steps_outside_the_rules_are_refused(conn: Connection, key: str, kind: str) -> None:
    as_user(conn, ALICE)
    with pytest.raises(DBAPIError, match="check constraint"):
        add_step(conn, uuid.uuid4(), key, kind=kind)


def test_an_event_expires_after_five_minutes_and_is_reaped(
    migrated_engine: Engine, conn: Connection, seeded: Seeded
) -> None:
    conn.execute(text("RESET ROLE"))  # the owner ages one row, as six minutes would
    conn.execute(text("UPDATE conversation.message_event SET created_at = now() - "
                      "interval '6 minutes' WHERE seq = 0"))  # fmt: skip
    as_user(conn, ALICE)
    assert count(conn, "message_event") == 1  # invisible at once, reaper or not
    conn.execute(text("SET LOCAL ROLE utinix_worker"))
    assert conn.execute(text("SELECT ops.reap_message_events()")).scalar_one() >= 1  # shared DB
    conn.execute(text("RESET ROLE"))
    left = text("SELECT seq FROM conversation.message_event WHERE message_id = :m")
    assert conn.execute(left, {"m": MESSAGE}).scalars().all() == [1]
    as_user(conn, ALICE)
    assert count(conn, "message_event") == 1


def test_workflow_steps_keep_their_180_day_floor(conn: Connection, seeded: Seeded) -> None:
    conn.execute(text("SET LOCAL ROLE utinix_worker"))
    reap = text("SELECT ops.reap_workflow_steps(:d)")
    today = datetime.now(UTC).date()
    for inside in (today, today - timedelta(days=179), None):
        with pytest.raises(DBAPIError, match="180-day floor"), conn.begin_nested():
            conn.execute(reap, {"d": inside})
    assert conn.execute(reap, {"d": today - timedelta(days=181)}).scalar_one() == 0
    as_user(conn, ALICE)
    assert count(conn, "workflow_step") == 2


def test_api_cannot_reap(conn: Connection) -> None:
    for sql in ("SELECT ops.reap_message_events()", "SELECT ops.reap_workflow_steps('2020-01-01')"):
        with pytest.raises(ProgrammingError, match="permission denied"), conn.begin_nested():
            conn.execute(text(sql))


def test_comments_carry_a_privacy_class(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as c:
        rows = c.execute(
            text("SELECT a.attrelid::regclass, a.attname, col_description(a.attrelid, a.attnum) "
                 "FROM pg_attribute a WHERE a.attrelid IN ('conversation.message_event'::regclass,"
                 " 'conversation.workflow_step'::regclass) AND a.attnum > 0 "
                 "AND NOT a.attisdropped")
        ).all()  # fmt: skip
    assert len(rows) == 15  # 8 + 7 columns
    assert all(str(r[2] or "").split(":")[0] in {"ORG", "PER", "RST", "AUD"} for r in rows), rows
