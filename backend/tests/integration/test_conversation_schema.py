"""Migration 0008: each user sees only their own chats; messages partition by month."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

pytestmark = pytest.mark.integration

ORG = uuid.uuid4()


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        c.execute(text("SET LOCAL ROLE utinix_api"))
        yield c
        tx.rollback()


def as_user(conn: Connection, user: uuid.UUID, roles: list[str] | None = None) -> None:
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
        {"o": ORG, "u": user, "r": roles or ["member"]},
    )


def new_chat(conn: Connection, user: uuid.UUID) -> uuid.UUID:
    return conn.execute(
        text("INSERT INTO conversation.chat (org_id, user_id, title) "
             "VALUES (:o, :u, 'Leave question') RETURNING id"),
        {"o": ORG, "u": user},
    ).scalar_one()  # fmt: skip


def add_message(conn: Connection, chat: uuid.UUID, user: uuid.UUID) -> tuple[uuid.UUID, object]:
    row = conn.execute(
        text("INSERT INTO conversation.message (org_id, chat_id, user_id, role, text) "
             "VALUES (:o, :c, :u, 'user', 'How many leave days?') RETURNING id, created_at"),
        {"o": ORG, "c": chat, "u": user},
    ).one()  # fmt: skip
    return row[0], row[1]


def test_user_sees_only_own_chats_even_as_admin(conn: Connection) -> None:
    alice, bob = uuid.uuid4(), uuid.uuid4()
    as_user(conn, alice)
    chat = new_chat(conn, alice)
    add_message(conn, chat, alice)
    as_user(conn, bob, ["platform_admin", "auditor"])
    assert conn.execute(text("SELECT count(*) FROM conversation.chat")).scalar_one() == 0
    assert conn.execute(text("SELECT count(*) FROM conversation.message")).scalar_one() == 0


def test_cannot_post_into_another_users_chat(conn: Connection) -> None:
    alice, bob = uuid.uuid4(), uuid.uuid4()
    as_user(conn, alice)
    chat = new_chat(conn, alice)
    as_user(conn, bob)
    with pytest.raises(ProgrammingError, match="row-level security"):
        add_message(conn, chat, bob)


def test_messages_are_append_only(conn: Connection) -> None:
    alice = uuid.uuid4()
    as_user(conn, alice)
    add_message(conn, new_chat(conn, alice), alice)
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text("UPDATE conversation.message SET text = 'changed'"))


def test_assistant_refusal_needs_a_reason(conn: Connection) -> None:
    alice = uuid.uuid4()
    as_user(conn, alice)
    chat = new_chat(conn, alice)
    with pytest.raises(IntegrityError):
        conn.execute(
            text("INSERT INTO conversation.message (org_id, chat_id, user_id, role, status) "
                 "VALUES (:o, :c, :u, 'assistant', 'refused')"),
            {"o": ORG, "c": chat, "u": alice},
        )  # fmt: skip


def test_message_lands_in_its_month_partition(conn: Connection) -> None:
    alice = uuid.uuid4()
    as_user(conn, alice)
    msg, _ = add_message(conn, new_chat(conn, alice), alice)
    partition = conn.execute(
        text("SELECT tableoid::regclass::text FROM conversation.message WHERE id = :m"), {"m": msg}
    ).scalar_one()
    assert partition.startswith("conversation.message_2")


def test_feedback_and_citation_follow_the_message_owner(conn: Connection) -> None:
    alice, bob = uuid.uuid4(), uuid.uuid4()
    as_user(conn, alice)
    msg, at = add_message(conn, new_chat(conn, alice), alice)
    conn.execute(
        text("INSERT INTO conversation.feedback (org_id, message_id, message_created_at, user_id, "
             "rating, reason) VALUES (:o, :m, :t, :u, 'down', 'wrong_answer')"),
        {"o": ORG, "m": msg, "t": at, "u": alice},
    )  # fmt: skip
    as_user(conn, bob)
    with pytest.raises(ProgrammingError, match="row-level security"):
        conn.execute(
            text("INSERT INTO conversation.feedback (org_id, message_id, message_created_at, "
                 "user_id, rating) VALUES (:o, :m, :t, :u, 'up')"),
            {"o": ORG, "m": msg, "t": at, "u": bob},
        )  # fmt: skip


def test_preferences_are_private(conn: Connection) -> None:
    alice, bob = uuid.uuid4(), uuid.uuid4()
    as_user(conn, alice)
    conn.execute(
        text("INSERT INTO conversation.user_preference (org_id, user_id, key, value) "
             "VALUES (:o, :u, 'answer.length', '\"short\"')"),
        {"o": ORG, "u": alice},
    )  # fmt: skip
    as_user(conn, bob)
    count = conn.execute(text("SELECT count(*) FROM conversation.user_preference"))
    assert count.scalar_one() == 0


def test_api_cannot_create_partitions(conn: Connection) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        conn.execute(
            text("SELECT ops.ensure_month_partitions('conversation.message', now()::date, 1)")
        )
