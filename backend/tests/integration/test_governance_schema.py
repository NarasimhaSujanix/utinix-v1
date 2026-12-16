"""Migration 0009: four-eyes ChangeRequests are the only way a policy value changes (I-9)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

pytestmark = pytest.mark.integration

ORG = uuid.uuid4()
PROPOSER, APPROVER = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        c.execute(text("SET LOCAL ROLE utinix_api"))
        yield c
        tx.rollback()


def as_user(conn: Connection, user: uuid.UUID, roles: list[str]) -> None:
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
        {"o": ORG, "u": user, "r": roles},
    )


def propose(conn: Connection, after: float = 92.5) -> uuid.UUID:
    as_user(conn, PROPOSER, ["platform_admin"])
    return conn.execute(
        text("INSERT INTO governance.change_request (org_id, kind, target_ref, diff, "
             "proposer_id, reason) VALUES (:o, 'release_gate', 'proof.release_gate_pct', "
             ":d, :p, 'Raise the gate after the golden set grew') RETURNING id"),
        {"o": ORG, "d": json.dumps({"before": 90, "after": after}), "p": PROPOSER},
    ).scalar_one()  # fmt: skip


def approve(conn: Connection, cr: uuid.UUID, user: uuid.UUID, role: str) -> None:
    as_user(conn, user, [role])
    conn.execute(
        text("INSERT INTO governance.change_approval (change_request_id, org_id, approver_id, "
             "role, decision) VALUES (:c, :o, :u, :r, 'approve')"),
        {"c": cr, "o": ORG, "u": user, "r": role},
    )  # fmt: skip


def apply(conn: Connection, cr: uuid.UUID) -> int:
    q = "SELECT governance.apply_change_request(:c)"
    return conn.execute(text(q), {"c": cr}).scalar_one()


def test_approved_change_sets_the_value_and_queues_an_audit_event(conn: Connection) -> None:
    cr = propose(conn)
    approve(conn, cr, APPROVER, "platform_admin")
    assert apply(conn, cr) == 1
    value = conn.execute(
        text("SELECT value FROM governance.policy_value WHERE key = 'proof.release_gate_pct'")
    ).scalar_one()
    assert value == 92.5
    status = conn.execute(
        text("SELECT status FROM governance.change_request WHERE id = :c"), {"c": cr}
    ).scalar_one()
    assert status == "applied"
    cr2 = propose(conn, after=95)
    approve(conn, cr2, APPROVER, "platform_admin")
    assert apply(conn, cr2) == 2  # version goes up


def test_proposer_cannot_approve(conn: Connection) -> None:
    cr = propose(conn)
    with pytest.raises(DBAPIError, match="proposer cannot approve"):
        approve(conn, cr, PROPOSER, "platform_admin")


def test_approver_needs_the_role_they_claim(conn: Connection) -> None:
    cr = propose(conn)
    as_user(conn, APPROVER, ["member"])
    with pytest.raises(DBAPIError):  # a member can't even see the request, so it's never open
        conn.execute(
            text("INSERT INTO governance.change_approval (change_request_id, org_id, "
                 "approver_id, role, decision) VALUES (:c, :o, :u, 'platform_admin', 'approve')"),
            {"c": cr, "o": ORG, "u": APPROVER},
        )  # fmt: skip


def test_apply_without_approval_fails(conn: Connection) -> None:
    cr = propose(conn)
    with pytest.raises(DBAPIError, match="approvals are missing"):
        apply(conn, cr)


def test_api_cannot_write_policy_values_or_mark_applied(conn: Connection) -> None:
    cr = propose(conn)
    conn.execute(text("SAVEPOINT s"))
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(
            text("INSERT INTO governance.policy_value (org_id, key, scope, value, version, "
                 "applied_cr_id) VALUES (:o, 'x.y', 'org', '1', 1, :c)"),
            {"o": ORG, "c": cr},
        )  # fmt: skip
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    with pytest.raises(ProgrammingError, match="row-level security"):
        conn.execute(
            text("UPDATE governance.change_request SET status = 'applied' WHERE id = :c"),
            {"c": cr},
        )


def test_another_org_cannot_apply(conn: Connection) -> None:
    cr = propose(conn)
    approve(conn, cr, APPROVER, "platform_admin")
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', '{platform_admin}')"),
        {"o": uuid.uuid4(), "u": APPROVER},
    )
    with pytest.raises(DBAPIError, match="not applicable"):
        apply(conn, cr)


def test_admin_cannot_approve_in_a_role_they_do_not_hold(conn: Connection) -> None:
    cr = propose(conn)
    as_user(conn, APPROVER, ["security_admin"])
    with pytest.raises(ProgrammingError, match="row-level security"):
        conn.execute(
            text("INSERT INTO governance.change_approval (change_request_id, org_id, "
                 "approver_id, role, decision) VALUES (:c, :o, :u, 'platform_admin', 'approve')"),
            {"c": cr, "o": ORG, "u": APPROVER},
        )  # fmt: skip


@pytest.mark.parametrize(
    "required",
    [
        [{"role": "platform_admin", "count": 0}],
        [{"role": "member", "count": 1}],
        [{"role": "platform_admin"}],
        [],
    ],
)
def test_proposer_cannot_waive_the_approvals(conn: Connection, required: object) -> None:
    as_user(conn, PROPOSER, ["platform_admin"])
    with pytest.raises(DBAPIError, match="check constraint"):
        conn.execute(
            text("INSERT INTO governance.change_request (org_id, kind, target_ref, diff, "
                 "proposer_id, reason, required) VALUES (:o, 'release_gate', "
                 "'proof.release_gate_pct', '{\"after\": 0}', :p, 'x', :r)"),
            {"o": ORG, "p": PROPOSER, "r": json.dumps(required)},
        )  # fmt: skip


def test_a_closed_request_is_never_reopened(conn: Connection) -> None:
    cr = propose(conn)
    conn.execute(
        text("UPDATE governance.change_request SET status = 'rejected' WHERE id = :c"), {"c": cr}
    )
    reopened = conn.execute(
        text("UPDATE governance.change_request SET status = 'pending' WHERE id = :c"), {"c": cr}
    )
    assert reopened.rowcount == 0
