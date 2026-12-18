"""Migration 0017: connector tokens are sealed, revocation moves the epoch, and RLS keeps
connections inside their org and with their owner."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

pytestmark = pytest.mark.integration

SEALED = b"\x01\x00\x00\x00\x01" + os.urandom(12 + 16 + 8)  # format, version, nonce, ct+tag


@dataclass(frozen=True)
class Org:
    id: uuid.UUID
    connector: uuid.UUID
    alice: uuid.UUID
    bob: uuid.UUID


def make_org(c: Connection) -> Org:
    org = c.execute(
        text("INSERT INTO identity.org (name, slug) VALUES ('D', :s) RETURNING id"),
        {"s": f"org-{uuid.uuid4().hex[:8]}"},
    ).scalar_one()
    users = [
        c.execute(
            text(
                "INSERT INTO identity.app_user (org_id, idp_subject, display_name) "
                "VALUES (:o, :s, 'U') RETURNING id"
            ),
            {"o": org, "s": uuid.uuid4().hex},
        ).scalar_one()
        for _ in range(2)
    ]
    connector = c.execute(
        text(
            "INSERT INTO integration.connector (org_id, slug, display_name, kind) "
            "VALUES (:o, 'sharepoint', 'SharePoint', 'oauth_api') RETURNING id"
        ),
        {"o": org},
    ).scalar_one()
    return Org(org, connector, users[0], users[1])


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def act_as(
    c: Connection, role: str, org: Org, user: uuid.UUID | None, roles: list[str] | None = None
) -> None:
    c.execute(text(f"SET LOCAL ROLE {role}"))
    c.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
        {"o": org.id, "u": user, "r": roles or ["member"]},
    )


def connect(
    c: Connection, org: Org, owner: uuid.UUID | None, by: uuid.UUID, **kw: object
) -> uuid.UUID:
    row: dict[str, object] = {"o": org.id, "c": org.connector, "u": owner, "b": by, "t": SEALED}
    return c.execute(
        text(
            "INSERT INTO integration.connection (org_id, connector_id, owner_user_id, "
            "connected_by, access_token, refresh_token) VALUES (:o, :c, :u, :b, :t, :t) "
            "RETURNING id"
        ),
        row | kw,
    ).scalar_one()


def visible(c: Connection) -> set[uuid.UUID]:
    return set(c.execute(text("SELECT id FROM integration.connection")).scalars())


def test_token_columns_are_rst_and_reject_cleartext(conn: Connection) -> None:
    classes = conn.execute(
        text(
            "SELECT a.attname, col_description(a.attrelid, a.attnum) FROM pg_attribute a "
            "WHERE a.attrelid = 'integration.connection'::regclass "
            "AND a.attname IN ('access_token', 'refresh_token')"
        )
    ).all()
    assert {name: comment.split(":")[0] for name, comment in classes} == {
        "access_token": "RST",
        "refresh_token": "RST",
    }
    org = make_org(conn)
    with pytest.raises(IntegrityError):
        connect(conn, org, org.alice, org.alice, t=b"ya29.a-cleartext-token-of-some-length!!")


def test_revoke_must_wipe_tokens_and_move_the_epoch(conn: Connection) -> None:
    org = make_org(conn)
    cid = connect(conn, org, org.alice, org.alice)
    revoke = (
        "UPDATE integration.connection SET status = 'revoked', revoked_at = now(), "
        "revoked_by = :u, access_token = NULL, refresh_token = NULL, token_epoch = :e "
        "WHERE id = :i"
    )
    with pytest.raises(DBAPIError, match="move the token epoch forward"), conn.begin_nested():
        conn.execute(text(revoke), {"u": org.alice, "e": 1, "i": cid})
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(
            text(
                "UPDATE integration.connection SET status = 'revoked', revoked_at = now(), "
                "revoked_by = :u, token_epoch = 2 WHERE id = :i"
            ),
            {"u": org.alice, "i": cid},
        )
    conn.execute(text(revoke), {"u": org.alice, "e": 2, "i": cid})
    with pytest.raises(DBAPIError, match="only moves forward"), conn.begin_nested():
        conn.execute(
            text("UPDATE integration.connection SET token_epoch = 1 WHERE id = :i"), {"i": cid}
        )


def test_owner_is_immutable_and_one_live_connection_per_owner(conn: Connection) -> None:
    org = make_org(conn)
    cid = connect(conn, org, org.alice, org.alice)
    with pytest.raises(DBAPIError, match="immutable"), conn.begin_nested():
        conn.execute(
            text("UPDATE integration.connection SET owner_user_id = :b WHERE id = :i"),
            {"b": org.bob, "i": cid},
        )
    with pytest.raises(IntegrityError), conn.begin_nested():
        connect(conn, org, org.alice, org.alice)
    connect(conn, org, None, org.alice)  # a shared one is a different live connection


def test_personal_connection_is_its_owners_and_admins_only(conn: Connection) -> None:
    org = make_org(conn)
    alices = connect(conn, org, org.alice, org.alice)
    shared = connect(conn, org, None, org.alice)
    act_as(conn, "utinix_api", org, org.bob)
    assert visible(conn) == {shared}
    updated = conn.execute(
        text("UPDATE integration.connection SET status = 'error' WHERE id = :i"), {"i": alices}
    )
    assert updated.rowcount == 0
    act_as(conn, "utinix_api", org, org.alice)
    assert visible(conn) == {alices, shared}
    act_as(conn, "utinix_api", org, org.bob, ["security_admin"])
    assert visible(conn) == {alices, shared}


def test_only_a_platform_admin_adds_shared_connections_and_connectors(conn: Connection) -> None:
    org = make_org(conn)
    act_as(conn, "utinix_api", org, org.bob)
    connect(conn, org, org.bob, org.bob)  # your own account: fine
    with pytest.raises(ProgrammingError, match="row-level security"), conn.begin_nested():
        connect(conn, org, None, org.bob)
    with pytest.raises(ProgrammingError, match="row-level security"), conn.begin_nested():
        connect(conn, org, org.alice, org.bob)  # someone else's account
    with pytest.raises(ProgrammingError, match="row-level security"), conn.begin_nested():
        conn.execute(
            text(
                "INSERT INTO integration.connector (org_id, slug, display_name, kind) "
                "VALUES (:o, 'servicenow', 'ServiceNow', 'mcp')"
            ),
            {"o": org.id},
        )
    act_as(conn, "utinix_api", org, org.bob, ["platform_admin"])
    connect(conn, org, None, org.bob)
