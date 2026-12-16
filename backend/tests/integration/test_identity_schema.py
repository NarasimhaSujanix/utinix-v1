"""Migration 0004: identity tables isolate orgs and keep role grants with admins."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

pytestmark = pytest.mark.integration


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def new_org(conn: Connection) -> uuid.UUID:
    slug = f"org-{uuid.uuid4().hex[:8]}"
    return conn.execute(
        text("INSERT INTO identity.org (name, slug) VALUES ('DISCOM', :s) RETURNING id"),
        {"s": slug},
    ).scalar_one()


def new_user(conn: Connection, org: uuid.UUID) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO identity.app_user (org_id, idp_subject, display_name) "
            "VALUES (:o, :s, 'Test User') RETURNING id"
        ),
        {"o": org, "s": uuid.uuid4().hex},
    ).scalar_one()


def act_as(conn: Connection, org: uuid.UUID, user: uuid.UUID, roles: list[str]) -> None:
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"), {"o": org, "u": user, "r": roles}
    )


def grant(conn: Connection, org: uuid.UUID, user: uuid.UUID, by: uuid.UUID, role: str) -> None:
    conn.execute(
        text(
            "INSERT INTO identity.role_assignment (org_id, user_id, role, granted_by) "
            "VALUES (:o, :u, :r, :b)"
        ),
        {"o": org, "u": user, "r": role, "b": by},
    )


def test_users_of_another_org_are_invisible(conn: Connection) -> None:
    org_a, org_b = new_org(conn), new_org(conn)
    me, _ = new_user(conn, org_a), new_user(conn, org_b)
    act_as(conn, org_a, me, ["member"])
    assert conn.execute(text("SELECT count(*) FROM identity.app_user")).scalar_one() == 1
    assert conn.execute(text("SELECT id FROM identity.org")).scalars().all() == [org_a]


def test_idp_subject_is_unique_per_org(conn: Connection) -> None:
    org = new_org(conn)
    conn.execute(
        text(
            "INSERT INTO identity.app_user (org_id, idp_subject, display_name) "
            "VALUES (:o, 'sub-1', 'A')"
        ),
        {"o": org},
    )
    with pytest.raises(IntegrityError):
        conn.execute(
            text(
                "INSERT INTO identity.app_user (org_id, idp_subject, display_name) "
                "VALUES (:o, 'sub-1', 'B')"
            ),
            {"o": org},
        )


@pytest.mark.parametrize("name", ["HR-CO,VIG", ""])
def test_group_names_cannot_hold_commas(conn: Connection, name: str) -> None:
    org = new_org(conn)
    with pytest.raises(IntegrityError):
        conn.execute(
            text("INSERT INTO identity.user_group (org_id, name, source) VALUES (:o, :n, 'local')"),
            {"o": org, "n": name},
        )


def test_unknown_role_is_rejected(conn: Connection) -> None:
    org = new_org(conn)
    with pytest.raises(IntegrityError):
        grant(conn, org, new_user(conn, org), new_user(conn, org), "superuser")


def test_admin_grants_a_role_to_someone_else(conn: Connection) -> None:
    org = new_org(conn)
    admin, target = new_user(conn, org), new_user(conn, org)
    act_as(conn, org, admin, ["security_admin"])
    grant(conn, org, target, admin, "auditor")
    assert conn.execute(text("SELECT role FROM identity.role_assignment")).scalars().all() == [
        "auditor"
    ]


def test_member_cannot_grant_roles(conn: Connection) -> None:
    org = new_org(conn)
    member, target = new_user(conn, org), new_user(conn, org)
    act_as(conn, org, member, ["member"])
    with pytest.raises(ProgrammingError, match="row-level security"):
        grant(conn, org, target, member, "auditor")


def test_admin_cannot_grant_to_self(conn: Connection) -> None:
    org = new_org(conn)
    admin = new_user(conn, org)
    act_as(conn, org, admin, ["platform_admin"])
    with pytest.raises(DBAPIError):
        grant(conn, org, admin, admin, "auditor")


def test_api_cannot_rename_the_org(conn: Connection) -> None:
    org = new_org(conn)
    act_as(conn, org, new_user(conn, org), ["platform_admin"])
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text("UPDATE identity.org SET name = 'x'"))


def test_nobody_changes_the_release_gate_through_the_api(conn: Connection) -> None:
    org = new_org(conn)
    act_as(conn, org, new_user(conn, org), ["platform_admin"])
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text("UPDATE identity.org SET release_gate_pct = 0"))


def test_member_cannot_join_a_group(conn: Connection) -> None:
    org = new_org(conn)
    member = new_user(conn, org)
    hr = conn.execute(
        text("INSERT INTO identity.user_group (org_id, name, source) VALUES (:o, 'HR-CO', 'local') "
             "RETURNING id"),
        {"o": org},
    ).scalar_one()  # fmt: skip
    act_as(conn, org, member, ["member"])
    with pytest.raises(ProgrammingError, match="row-level security"):
        conn.execute(
            text("INSERT INTO identity.group_member (org_id, group_id, user_id, source) "
                 "VALUES (:o, :g, :u, 'local')"),
            {"o": org, "g": hr, "u": member},
        )  # fmt: skip


def test_directory_sync_writes_memberships(conn: Connection) -> None:
    org = new_org(conn)
    user = new_user(conn, org)
    act_as(conn, org, user, ["directory_sync"])
    group = conn.execute(
        text("INSERT INTO identity.user_group (org_id, name, source, external_id) "
             "VALUES (:o, 'VIG', 'idp', 'g-1') RETURNING id"),
        {"o": org},
    ).scalar_one()  # fmt: skip
    conn.execute(
        text("INSERT INTO identity.group_member (org_id, group_id, user_id, source) "
             "VALUES (:o, :g, :u, 'idp')"),
        {"o": org, "g": group, "u": user},
    )  # fmt: skip


def test_references_stay_inside_one_org(conn: Connection) -> None:
    org_a, org_b = new_org(conn), new_org(conn)
    user_a, user_b = new_user(conn, org_a), new_user(conn, org_b)
    group_b = conn.execute(
        text("INSERT INTO identity.user_group (org_id, name, source) VALUES (:o, 'VIG', 'local') "
             "RETURNING id"),
        {"o": org_b},
    ).scalar_one()  # fmt: skip
    conn.execute(text("SAVEPOINT s"))
    with pytest.raises(IntegrityError):
        conn.execute(
            text("INSERT INTO identity.group_member (org_id, group_id, user_id, source) "
                 "VALUES (:a, :g, :u, 'local')"),
            {"a": org_a, "g": group_b, "u": user_a},
        )  # fmt: skip
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    with pytest.raises(IntegrityError):
        grant(conn, org_a, user_b, user_a, "auditor")


def test_only_a_platform_admin_grants_admin_roles(conn: Connection) -> None:
    org = new_org(conn)
    security, platform, target = new_user(conn, org), new_user(conn, org), new_user(conn, org)
    conn.execute(text("SAVEPOINT s"))
    act_as(conn, org, security, ["security_admin"])
    with pytest.raises(ProgrammingError, match="row-level security"):
        grant(conn, org, target, security, "platform_admin")
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    act_as(conn, org, platform, ["platform_admin"])
    grant(conn, org, target, platform, "security_admin")
