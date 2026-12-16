"""Migration 0005: object metadata, quarantine-first uploads, final verdicts, legal hold."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

pytestmark = pytest.mark.integration

ORG_A, ORG_B = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def act_as(conn: Connection, role: str, org: uuid.UUID, roles: list[str] | None = None) -> None:
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
        {"o": org, "u": uuid.uuid4(), "r": roles or ["member"]},
    )


def upload(conn: Connection, org: uuid.UUID, **overrides: object) -> uuid.UUID:
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    row: dict[str, object] = {
        "o": org,
        "b": "ut-quarantine",
        "k": f"sha256/{sha[:2]}/{sha[2:4]}/{sha}",
        "s": sha,
        "st": "pending",
    } | overrides
    return conn.execute(
        text(
            "INSERT INTO storage.stored_object (org_id, bucket, object_key, sha256, size_bytes, "
            "sniffed_mime, scan_status, privacy_class) "
            "VALUES (:o, :b, :k, :s, 10, 'application/pdf', :st, 'ORG') RETURNING id"
        ),
        row,
    ).scalar_one()


def test_key_must_be_content_addressed(conn: Connection) -> None:
    with pytest.raises(IntegrityError):
        upload(conn, ORG_A, k="uploads/leave-rules.pdf")


def test_api_upload_lands_in_quarantine_only(conn: Connection) -> None:
    act_as(conn, "utinix_api", ORG_A)
    upload(conn, ORG_A)
    with pytest.raises(ProgrammingError, match="row-level security"):
        upload(conn, ORG_A, b="ut-documents", st="clean")


def test_unscanned_object_cannot_leave_quarantine(conn: Connection) -> None:
    with pytest.raises(IntegrityError):
        upload(conn, ORG_A, b="ut-documents")


def test_worker_marks_clean_and_the_verdict_is_final(conn: Connection) -> None:
    obj = upload(conn, ORG_A)
    act_as(conn, "utinix_worker", ORG_A, ["scanner"])
    conn.execute(
        text(
            "UPDATE storage.stored_object SET scan_status = 'clean', scanned_at = now(), "
            "bucket = 'ut-documents' WHERE id = :i"
        ),
        {"i": obj},
    )
    with pytest.raises(DBAPIError, match="verdict is final"):
        conn.execute(
            text("UPDATE storage.stored_object SET scan_status = 'blocked' WHERE id = :i"),
            {"i": obj},
        )


def test_hash_and_size_are_immutable(conn: Connection) -> None:
    obj = upload(conn, ORG_A)
    with pytest.raises(DBAPIError, match="immutable"):
        conn.execute(
            text("UPDATE storage.stored_object SET size_bytes = 11 WHERE id = :i"), {"i": obj}
        )


def test_legal_hold_needs_security_admin_and_blocks_deletion(conn: Connection) -> None:
    obj = upload(conn, ORG_A)
    conn.execute(text("SAVEPOINT s"))
    act_as(conn, "utinix_api", ORG_A, ["platform_admin"])
    held = conn.execute(
        text("UPDATE storage.stored_object SET legal_hold = true WHERE id = :i"), {"i": obj}
    )
    assert held.rowcount == 0  # RLS: not a security admin
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    act_as(conn, "utinix_api", ORG_A, ["security_admin"])
    conn.execute(
        text("UPDATE storage.stored_object SET legal_hold = true WHERE id = :i"), {"i": obj}
    )
    conn.execute(text("RESET ROLE"))
    with pytest.raises(IntegrityError):
        conn.execute(
            text("UPDATE storage.stored_object SET deleted_at = now() WHERE id = :i"), {"i": obj}
        )


def test_other_orgs_objects_are_invisible(conn: Connection) -> None:
    upload(conn, ORG_A)
    upload(conn, ORG_B)
    act_as(conn, "utinix_worker", ORG_B)
    orgs = conn.execute(text("SELECT DISTINCT org_id FROM storage.stored_object")).scalars().all()
    assert orgs == [ORG_B]


def test_only_the_scanner_records_a_verdict(conn: Connection) -> None:
    obj = upload(conn, ORG_A)
    act_as(conn, "utinix_worker", ORG_A)
    with pytest.raises(DBAPIError, match="only the scanner"):
        conn.execute(
            text("UPDATE storage.stored_object SET scan_status = 'clean', scanned_at = now() "
                 "WHERE id = :i"),
            {"i": obj},
        )  # fmt: skip


def test_other_workers_cannot_register_clean_originals(conn: Connection) -> None:
    act_as(conn, "utinix_worker", ORG_A)
    with pytest.raises(ProgrammingError, match="row-level security"):
        upload(conn, ORG_A, b="ut-user-files", st="clean")


def test_shared_bytes_are_kept_while_any_org_uses_or_holds_them(conn: Connection) -> None:
    sha = hashlib.sha256(b"same circular").hexdigest()
    key = f"sha256/{sha[:2]}/{sha[2:4]}/{sha}"
    held = upload(conn, ORG_A, k=key, s=sha)
    other = upload(conn, ORG_B, k=key, s=sha)
    conn.execute(
        text("UPDATE storage.stored_object SET legal_hold = true WHERE id = :i"), {"i": held}
    )
    conn.execute(
        text("UPDATE storage.stored_object SET deleted_at = now() WHERE id = :i"), {"i": other}
    )

    def releasable() -> bool:
        return conn.execute(
            text("SELECT storage.bytes_releasable('ut-quarantine', :k)"), {"k": key}
        ).scalar_one()

    act_as(conn, "utinix_worker", ORG_B)
    assert releasable() is False  # org A's row is on hold, though org B cannot see it
    conn.execute(text("RESET ROLE"))
    conn.execute(
        text(
            "UPDATE storage.stored_object SET legal_hold = false, deleted_at = now() WHERE id = :i"
        ),
        {"i": held},
    )
    act_as(conn, "utinix_worker", ORG_B)
    assert releasable() is True
