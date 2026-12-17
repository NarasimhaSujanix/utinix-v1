"""Migration 0011: promote only with a passing gate and an applied ChangeRequest (AD-AS-11)."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

pytestmark = pytest.mark.integration

ORG = uuid.uuid4()
OWNER, OTHER = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def act(conn: Connection, role: str, user: uuid.UUID, roles: list[str]) -> None:
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
        {"o": ORG, "u": user, "r": roles},
    )


def scalar(conn: Connection, sql: str, **params: object) -> uuid.UUID:
    return conn.execute(text(sql), params).scalar_one()


def seed(conn: Connection, passed: bool) -> tuple[uuid.UUID, uuid.UUID]:
    """Assistant + version + test set + eval run + release check; returns (version, check)."""
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    obj = scalar(conn, "INSERT INTO storage.stored_object (org_id, bucket, object_key, sha256, "
        "size_bytes, sniffed_mime, scan_status, scanned_at, scan_engine, privacy_class) "
        "VALUES (:o, 'ut-artifacts', :k, :s, 1, 'application/json', 'clean', now(), "
        "'clamav:1.4', 'ORG') RETURNING id",
        o=ORG, s=sha, k=f"sha256/{sha[:2]}/{sha[2:4]}/{sha}")  # fmt: skip
    act(conn, "utinix_api", OWNER, ["assistant_owner"])
    assistant = scalar(conn, "INSERT INTO assistant.assistant (org_id, slug, name, owner_user_id) "
        "VALUES (:o, :s, 'HR rules', :u) RETURNING id",
        o=ORG, s=f"hr-{sha[:8]}", u=OWNER)  # fmt: skip
    version = scalar(conn, "INSERT INTO assistant.assistant_version (org_id, assistant_id, "
        "version_no, config, created_by) VALUES (:o, :a, 1, '{\"route\": \"general\"}', :u) "
        "RETURNING id", o=ORG, a=assistant, u=OWNER)  # fmt: skip
    test_set = scalar(conn, "INSERT INTO assistant.test_set (org_id, assistant_id, kind, name, "
        "version, case_count, object_id, created_by) VALUES (:o, :a, 'golden', :n, 1, 300, :b, "
        ":u) RETURNING id", o=ORG, a=assistant, n=f"golden-{sha[:8]}", b=obj, u=OWNER)  # fmt: skip
    run = scalar(conn, "INSERT INTO assistant.eval_run (org_id, assistant_version_id, "
        "test_set_id) VALUES (:o, :v, :t) RETURNING id", o=ORG, v=version, t=test_set)  # fmt: skip
    act(conn, "utinix_worker", OWNER, [])
    check = scalar(conn, "INSERT INTO assistant.release_check (org_id, assistant_version_id, "
        "eval_run_id, gates, results, passed) VALUES (:o, :v, :r, '{\"correct\": 80}', "
        "'{\"correct\": 84.5}', :p) RETURNING id", o=ORG, v=version, r=run, p=passed)  # fmt: skip
    return version, check


def change_request(
    conn: Connection, applied: bool, version: uuid.UUID, kind: str = "assistant_promotion"
) -> uuid.UUID:
    act(conn, "utinix_api", OWNER, ["assistant_owner"])
    cr = scalar(conn, "INSERT INTO governance.change_request (org_id, kind, target_ref, diff, "
        "proposer_id, reason, required) VALUES (:o, :k, 'assistant.hr', "
        ":d, :u, 'Promote v1', :req) RETURNING id", o=ORG, u=OWNER, k=kind,
        d=json.dumps({"after": str(version)}),
        req=json.dumps([{"role": "platform_admin", "count": 1}]))  # fmt: skip
    if applied:
        act(conn, "utinix_api", OTHER, ["platform_admin"])
        conn.execute(text("INSERT INTO governance.change_approval (change_request_id, org_id, "
            "approver_id, role, decision) VALUES (:c, :o, :u, 'platform_admin', 'approve')"),
            {"c": cr, "o": ORG, "u": OTHER})  # fmt: skip
        conn.execute(text("SELECT governance.apply_change_request(:c)"), {"c": cr})
    return cr


def release(conn: Connection, version: uuid.UUID, check: uuid.UUID, cr: uuid.UUID) -> None:
    act(conn, "utinix_api", OWNER, ["assistant_owner"])
    conn.execute(text("UPDATE assistant.release_check SET change_request_id = :c WHERE id = :k"),
                 {"c": cr, "k": check})  # fmt: skip
    conn.execute(text("UPDATE assistant.assistant_version SET status = 'released', "
                      "release_check_id = :k WHERE id = :v"),
                 {"k": check, "v": version})  # fmt: skip


def test_release_with_passing_check_and_applied_change(conn: Connection) -> None:
    version, check = seed(conn, passed=True)
    release(conn, version, check, change_request(conn, applied=True, version=version))
    released = conn.execute(
        text("SELECT released_at FROM assistant.assistant_version WHERE id = :v"), {"v": version}
    ).scalar_one()
    assert released is not None


def test_failed_gate_blocks_release(conn: Connection) -> None:
    version, check = seed(conn, passed=False)
    cr = change_request(conn, applied=True, version=version)
    with pytest.raises(DBAPIError, match="passing release check"):
        release(conn, version, check, cr)


def test_unapplied_change_request_blocks_release(conn: Connection) -> None:
    version, check = seed(conn, passed=True)
    cr = change_request(conn, applied=False, version=version)
    with pytest.raises(DBAPIError, match="applied change request"):
        release(conn, version, check, cr)


def test_released_version_is_immutable(conn: Connection) -> None:
    version, check = seed(conn, passed=True)
    release(conn, version, check, change_request(conn, applied=True, version=version))
    with pytest.raises(DBAPIError, match="immutable"):
        conn.execute(
            text("UPDATE assistant.assistant_version SET config = '{}' WHERE id = :v"),
            {"v": version},
        )


def test_author_cannot_approve_own_test_set(conn: Connection) -> None:
    seed(conn, passed=True)
    act(conn, "utinix_api", OWNER, ["assistant_owner"])
    with pytest.raises(IntegrityError):
        conn.execute(
            text("UPDATE assistant.test_set SET status = 'approved', approved_by = :u, "
                 "approved_at = now()"),
            {"u": OWNER},
        )  # fmt: skip


def test_members_see_only_published_assistants(conn: Connection) -> None:
    seed(conn, passed=True)
    act(conn, "utinix_api", OTHER, ["member"])
    assert scalar(conn, "SELECT count(*) FROM assistant.assistant") == 0
    assert scalar(conn, "SELECT count(*) FROM assistant.eval_run") == 0


@pytest.mark.parametrize("kind", ["assistant_promotion", "release_gate"])
def test_an_unrelated_applied_change_does_not_release(conn: Connection, kind: str) -> None:
    version, check = seed(conn, passed=True)
    other_version = uuid.uuid4()  # approval for another version, or another kind of change
    target = version if kind == "release_gate" else other_version
    cr = change_request(conn, applied=True, version=target, kind=kind)
    with pytest.raises(DBAPIError, match="applied change request"):
        release(conn, version, check, cr)
