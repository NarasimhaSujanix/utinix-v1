"""Sync HRMS into Utinix ``identity``, the way a directory connector would.

Reads HRMS only as the reader login, only through the ``api`` views, and only the columns in
``DIRECTORY_COLUMNS``: Aadhaar, phone, birth date and address are never selected, so they can
never be copied (I-6). Writes the dev Utinix database as its owner, inside one transaction with
the ``directory_sync`` request context set (the role the identity RLS policies expect).

Idempotent: departments, users, groups, memberships and role grants are upserted; a person who
left HRMS (or vanished from it) becomes ``left`` and loses the memberships and sync-granted roles;
memberships that no longer apply are removed. Users the sync does not own (subjects that are not
HRMS employee codes) and roles granted by a person (``granted_by`` set) are left alone.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import LiteralString
from uuid import UUID

import psycopg
from psycopg import sql

from utinix_synth import db
from utinix_synth.hrms.model import grade_rank, groups_for
from utinix_synth.world import World
from utinix_synth.world.config import ORG_ID, ORG_NAME, ORG_SLUG

DIRECTORY_COLUMNS = (
    "code", "display_name", "department_code", "grade_code", "status", "official_email",
)  # fmt: skip
_DIRECTORY_QUERY: LiteralString = (
    "SELECT code, display_name, department_code, grade_code, status, official_email "
    "FROM api.employee_directory ORDER BY code"
)
_DEPARTMENT_QUERY: LiteralString = "SELECT code, name, head_code FROM api.department ORDER BY code"
SUBJECT_PATTERN = "^KP[0-9]{5}$"  # world/ids.py employee codes: the users this sync owns
PLATFORM_ADMIN_DEPARTMENT = "IT"  # its most senior grade holds platform_admin
SYNC_ROLES = ("platform_admin", "knowledge_owner")


@dataclass(frozen=True, slots=True)
class DirectoryEntry:
    code: str
    display_name: str
    department_code: str
    grade_code: str
    status: str
    official_email: str


@dataclass(frozen=True, slots=True)
class HrmsDepartment:
    code: str
    name: str
    head_code: str


@dataclass(frozen=True, slots=True)
class IdentityPlan:
    departments: tuple[HrmsDepartment, ...]
    users: tuple[DirectoryEntry, ...]
    groups: tuple[str, ...]
    memberships: frozenset[tuple[str, str]]  # (group name, employee code)
    roles: frozenset[tuple[str, str]]  # (employee code, role)


def plan_identity(
    departments: Sequence[HrmsDepartment], directory: Sequence[DirectoryEntry]
) -> IdentityPlan:
    """What identity should hold, from HRMS rows alone. Pure: unit-tested without a database."""
    groups: dict[str, None] = {}
    memberships: set[tuple[str, str]] = set()
    for d in departments:
        groups.update(dict.fromkeys(groups_for(d.code, "")))
    for u in directory:
        names = groups_for(u.department_code, u.grade_code)
        groups.update(dict.fromkeys(names))
        if u.status != "left":
            memberships.update((g, u.code) for g in names)
    active = {u.code for u in directory if u.status == "active"}
    roles = {(d.head_code, "knowledge_owner") for d in departments if d.head_code in active}
    it = [u for u in directory if u.department_code == PLATFORM_ADMIN_DEPARTMENT]
    if it:
        top = max(grade_rank(u.grade_code) for u in it)
        roles |= {
            (u.code, "platform_admin")
            for u in it
            if u.code in active and grade_rank(u.grade_code) == top
        }
    return IdentityPlan(
        tuple(departments), tuple(directory), tuple(groups), frozenset(memberships),
        frozenset(roles),
    )  # fmt: skip


def read_hrms() -> tuple[list[HrmsDepartment], list[DirectoryEntry]]:
    """Read the ``api`` views as the reader login, like a real connector."""
    with psycopg.connect(db.sources_reader_dsn("hrms")) as conn:
        departments = [HrmsDepartment(*row) for row in conn.execute(_DEPARTMENT_QUERY)]
        directory = [DirectoryEntry(*row) for row in conn.execute(_DIRECTORY_QUERY)]
    return departments, directory


def _ids(
    conn: psycopg.Connection, query: LiteralString, params: Sequence[object] = ()
) -> dict[str, UUID]:
    return {str(k): v for k, v in conn.execute(query, (ORG_ID, *params)).fetchall()}


def _write_directory(conn: psycopg.Connection, world: World, plan: IdentityPlan) -> dict[str, int]:
    uid = world.config.uid
    conn.execute(
        "INSERT INTO identity.org (id, name, slug) VALUES (%s, %s, %s) ON CONFLICT (id) DO UPDATE "
        "SET name = EXCLUDED.name, slug = EXCLUDED.slug "
        "WHERE (org.name, org.slug) IS DISTINCT FROM (EXCLUDED.name, EXCLUDED.slug)",
        (ORG_ID, ORG_NAME, ORG_SLUG),
    )
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO identity.department (id, org_id, code, name) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (org_id, code) DO UPDATE SET name = EXCLUDED.name "
            "WHERE department.name IS DISTINCT FROM EXCLUDED.name",
            [
                (uid("identity.department", d.code), ORG_ID, d.code, d.name)
                for d in plan.departments
            ],
        )
    dept_ids = _ids(conn, "SELECT code, id FROM identity.department WHERE org_id = %s")
    before = {
        str(s): (str(n), e, d, str(st))
        for s, n, e, d, st in conn.execute(
            "SELECT idp_subject, display_name, email, department_id, status FROM identity.app_user "
            "WHERE org_id = %s",
            (ORG_ID,),
        ).fetchall()
    }
    rows = [
        (uid("identity.app_user", u.code), ORG_ID, u.code, u.display_name, u.official_email,
         dept_ids[u.department_code], u.status)
        for u in plan.users
    ]  # fmt: skip
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO identity.app_user (id, org_id, idp_subject, display_name, email, "
            "department_id, status) VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (org_id, idp_subject) DO UPDATE SET display_name = EXCLUDED.display_name, "
            "email = EXCLUDED.email, department_id = EXCLUDED.department_id, "
            "status = EXCLUDED.status WHERE (app_user.display_name, app_user.email, "
            "app_user.department_id, app_user.status) IS DISTINCT FROM (EXCLUDED.display_name, "
            "EXCLUDED.email, EXCLUDED.department_id, EXCLUDED.status)",
            rows,
        )
    changed = sum(before.get(r[2]) != (r[3], r[4], r[5], r[6]) for r in rows)
    vanished = conn.execute(
        "UPDATE identity.app_user SET status = 'left' WHERE org_id = %s AND idp_subject ~ %s "
        "AND status <> 'left' AND NOT idp_subject = ANY(%s)",
        (ORG_ID, SUBJECT_PATTERN, [u.code for u in plan.users]),
    ).rowcount
    return {"users_changed": changed + vanished}


def _write_access(conn: psycopg.Connection, world: World, plan: IdentityPlan) -> dict[str, int]:
    uid = world.config.uid
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO identity.user_group (id, org_id, name, source, external_id) "
            "VALUES (%s, %s, %s, 'idp', %s) ON CONFLICT (org_id, name) DO UPDATE "
            "SET external_id = EXCLUDED.external_id WHERE user_group.source = 'idp' "
            "AND user_group.external_id IS DISTINCT FROM EXCLUDED.external_id",
            # Keycloak reports a top-level group as "/hr"; sign-in matches that path (#83).
            [(uid("identity.user_group", g), ORG_ID, g, f"/{g}") for g in plan.groups],
        )
    group_ids = _ids(conn, "SELECT name, id FROM identity.user_group WHERE org_id = %s")
    user_ids = _ids(
        conn,
        "SELECT idp_subject, id FROM identity.app_user WHERE org_id = %s AND idp_subject ~ %s",
        (SUBJECT_PATTERN,),
    )
    owned = list(user_ids.values())
    want = {(group_ids[g], user_ids[c]) for g, c in plan.memberships}
    have = set(
        conn.execute(
            "SELECT group_id, user_id FROM identity.group_member WHERE org_id = %s "
            "AND source = 'idp' AND user_id = ANY(%s)",
            (ORG_ID, owned),
        ).fetchall()
    )
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO identity.group_member (org_id, group_id, user_id, source) "
            "VALUES (%s, %s, %s, 'idp') ON CONFLICT (group_id, user_id) DO NOTHING",
            [(ORG_ID, g, u) for g, u in sorted(want - have)],
        )
        cur.executemany(
            "DELETE FROM identity.group_member WHERE group_id = %s AND user_id = %s "
            "AND source = 'idp'",
            sorted(have - want),
        )
    want_roles = {(user_ids[c], r) for c, r in plan.roles}
    have_roles = set(
        conn.execute(
            "SELECT user_id, role FROM identity.role_assignment WHERE org_id = %s "
            "AND granted_by IS NULL AND role = ANY(%s) AND user_id = ANY(%s)",
            (ORG_ID, list(SYNC_ROLES), owned),
        ).fetchall()
    )
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO identity.role_assignment (id, org_id, user_id, role) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (user_id, role) DO NOTHING",
            [(uid("identity.role_assignment", f"{u}:{r}"), ORG_ID, u, r)
             for u, r in sorted(want_roles - have_roles)],
        )  # fmt: skip
        cur.executemany(
            "DELETE FROM identity.role_assignment WHERE user_id = %s AND role = %s "
            "AND granted_by IS NULL",
            sorted(have_roles - want_roles),
        )
    return {
        "memberships_added": len(want - have),
        "memberships_removed": len(have - want),
        "roles_added": len(want_roles - have_roles),
        "roles_removed": len(have_roles - want_roles),
    }


def sync_identity(world: World) -> dict[str, int]:
    """Read HRMS through its ``api`` views and upsert Utinix identity. Returns counts."""
    departments, directory = read_hrms()
    plan = plan_identity(departments, directory)
    with psycopg.connect(db.utinix_admin_dsn()) as conn:
        conn.execute(
            "SELECT ops.set_request_context(%s, NULL, '{}'::text[], ARRAY['directory_sync'])",
            (ORG_ID,),
        )
        counts = _write_directory(conn, world, plan) | _write_access(conn, world, plan)
        for table in ("department", "app_user", "user_group", "group_member", "role_assignment"):
            query = sql.SQL("SELECT count(*) FROM {} WHERE org_id = %s").format(
                sql.Identifier("identity", table)
            )
            row = conn.execute(query, (ORG_ID,)).fetchone()
            counts[f"identity.{table}"] = 0 if row is None else int(row[0])
    return counts
