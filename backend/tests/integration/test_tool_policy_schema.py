"""`integration.tool_policy` (migration 0018, #268) on its own: raw SQL as each runtime role, so
the table's RLS, checks and grants are proven without any repository in between (leak probe)."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.connection_world import seed_org

pytestmark = pytest.mark.integration

TOOL = "search_files"
ROW = ("INSERT INTO integration.tool_policy "
       "(org_id, connector_id, tool, owner_user_id, policy, set_by) "
       "VALUES (:o, :c, :t, :w, :p, :u)")  # fmt: skip


@dataclass(frozen=True)
class Who:
    org: UUID
    user: UUID | None
    roles: tuple[str, ...] = ()


@dataclass(frozen=True)
class Seeded:
    alice: Who
    bob: Who
    admin: Who
    carol: Who  # platform admin of another org
    connector: UUID


def as_role(engine: Engine, role: str, who: Who | None, sql: str, **params: object) -> int:
    """Run `sql` as a runtime role under `who`'s request context; rows returned or touched."""
    with engine.connect() as c, c.begin():
        c.execute(text(f"SET LOCAL ROLE {role}"))
        if who is not None:
            c.execute(
                text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
                {"o": who.org, "u": who.user, "r": list(who.roles)},
            )
        result = c.execute(text(sql), params)
        return len(result.all()) if result.returns_rows else result.rowcount


@pytest.fixture
def seeded(migrated_engine: Engine) -> Seeded:
    org_a, (alice, bob, admin) = seed_org(migrated_engine, 3)
    org_b, (carol,) = seed_org(migrated_engine, 1)
    with migrated_engine.begin() as c:
        connector = c.execute(
            text("INSERT INTO integration.connector (org_id, slug, display_name, kind) "
                 "VALUES (:o, 'sharepoint', 'SharePoint', 'oauth_api') RETURNING id"),
            {"o": org_a},
        ).scalar_one()  # fmt: skip
    s = Seeded(Who(org_a, alice), Who(org_a, bob), Who(org_a, admin, ("security_admin",)),
               Who(org_b, carol, ("platform_admin",)), connector)  # fmt: skip
    # The allowed paths: a person's own setting, and an admin's org-wide block.
    as_role(migrated_engine, "utinix_api", s.alice, ROW, o=org_a, c=connector, t=TOOL,
            w=alice, p="always", u=alice)  # fmt: skip
    as_role(migrated_engine, "utinix_api", s.admin, ROW, o=org_a, c=connector, t="sites.read",
            w=None, p="blockedByAdmin", u=admin)  # fmt: skip
    return s


ALL_OF_A = "SELECT 1 FROM integration.tool_policy WHERE org_id = :o"


@pytest.mark.leak
@pytest.mark.parametrize("role", ["utinix_api", "utinix_worker"])
@pytest.mark.parametrize("context", ["other-org-admin", "no-context"])
def test_another_org_sees_nothing(
    seeded: Seeded, migrated_engine: Engine, role: str, context: str
) -> None:
    who = seeded.carol if context == "other-org-admin" else None
    seen = as_role(migrated_engine, role, who, ALL_OF_A, o=seeded.alice.org)
    assert seen == 0, f"{role} in {context} saw {seen} tool policies of another org"


@pytest.mark.leak
def test_a_persons_setting_is_theirs_alone(seeded: Seeded, migrated_engine: Engine) -> None:
    a = seeded.alice.user
    assert as_role(migrated_engine, "utinix_api", seeded.alice, ALL_OF_A, o=seeded.alice.org) == 2
    for who in (seeded.bob, seeded.admin):  # admins block for everyone; they read no one's
        assert as_role(migrated_engine, "utinix_api", who, ALL_OF_A, o=who.org) == 1
        for sql in (
            "UPDATE integration.tool_policy SET policy = 'blocked' WHERE owner_user_id = :a",
            "DELETE FROM integration.tool_policy WHERE owner_user_id = :a",
        ):
            assert as_role(migrated_engine, "utinix_api", who, sql, a=a) == 0
    # A worker acts for no person: the org's block only.
    worker = Who(seeded.alice.org, None)
    assert as_role(migrated_engine, "utinix_worker", worker, ALL_OF_A, o=worker.org) == 1


@pytest.mark.parametrize(
    ("who_key", "owner_key", "policy"),
    [
        ("bob", "alice", "always"),  # a row for someone else
        ("alice", None, "blockedByAdmin"),  # an org-wide block without an admin role
        ("alice", "alice", "blockedByAdmin"),  # the admin value on a person's row
        ("admin", "admin", "blockedByAdmin"),  # ... even for an admin
        ("admin", None, "always"),  # an org-wide row that is not a block
    ],
)
def test_rows_outside_the_rules_are_refused(
    seeded: Seeded, migrated_engine: Engine, who_key: str, owner_key: str | None, policy: str
) -> None:
    who: Who = getattr(seeded, who_key)
    owner = None if owner_key is None else getattr(seeded, owner_key).user
    with pytest.raises(DBAPIError):
        as_role(migrated_engine, "utinix_api", who, ROW, o=who.org, c=seeded.connector,
                t="other.tool", w=owner, p=policy, u=who.user)  # fmt: skip


def test_bad_tool_keys_and_identity_changes_are_refused(
    seeded: Seeded, migrated_engine: Engine
) -> None:
    a = seeded.alice
    for tool in ("", "has space", "-lead", "x" * 129):
        with pytest.raises(DBAPIError):
            as_role(migrated_engine, "utinix_api", a, ROW, o=a.org, c=seeded.connector, t=tool,
                    w=a.user, p="ask", u=a.user)  # fmt: skip
    with pytest.raises(DBAPIError):  # column grants: only policy and set_by may change
        as_role(migrated_engine, "utinix_api", a,
                "UPDATE integration.tool_policy SET owner_user_id = :b WHERE owner_user_id = :a",
                a=a.user, b=seeded.bob.user)  # fmt: skip
    with pytest.raises(DBAPIError):  # one setting per person and tool
        as_role(migrated_engine, "utinix_api", a, ROW, o=a.org, c=seeded.connector, t=TOOL,
                w=a.user, p="ask", u=a.user)  # fmt: skip


def test_comments_carry_a_privacy_class(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as c:
        rows = c.execute(
            text("SELECT a.attname, col_description(a.attrelid, a.attnum) FROM pg_attribute a "
                 "WHERE a.attrelid = 'integration.tool_policy'::regclass AND a.attnum > 0 "
                 "AND NOT a.attisdropped")
        ).all()  # fmt: skip
    assert rows
    assert all(str(r[1] or "").split(":")[0] in {"ORG", "PER", "RST", "AUD"} for r in rows), rows
