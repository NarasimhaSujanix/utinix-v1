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
            "scan_engine = 'clamav:1.4/27512', bucket = 'ut-documents' WHERE id = :i"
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


# Migration 0014: one row per owner, explained verdicts, no undelete.


def insert(conn: Connection, sha: str, owner: uuid.UUID | None, privacy: str = "ORG") -> None:
    conn.execute(
        text(
            "INSERT INTO storage.stored_object (org_id, bucket, object_key, sha256, size_bytes, "
            "sniffed_mime, privacy_class, owner_kind, owner_id) VALUES (:o, 'ut-quarantine', :k, "
            ":s, 10, 'application/pdf', :p, :ok, :oi)"
        ),
        {"o": ORG_A, "k": f"sha256/{sha[:2]}/{sha[2:4]}/{sha}", "s": sha, "p": privacy,
         "ok": "message" if owner else None, "oi": owner},
    )  # fmt: skip


def test_one_live_row_per_owner_privacy_and_content(conn: Connection) -> None:
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    chat_a, chat_b = uuid.uuid4(), uuid.uuid4()
    insert(conn, sha, chat_a)
    insert(conn, sha, chat_b)  # another chat: its own row, same bytes
    insert(conn, sha, chat_a, privacy="PER")  # another privacy class: its own row
    insert(conn, sha, None)
    for owner in (chat_a, None):  # NULL owners count as the same owner
        with pytest.raises(IntegrityError, match="one_per_owner"), conn.begin_nested():
            insert(conn, sha, owner)


def test_a_released_row_cannot_be_restored(conn: Connection) -> None:
    obj = upload(conn, ORG_A)
    conn.execute(
        text("UPDATE storage.stored_object SET deleted_at = now() WHERE id = :i"), {"i": obj}
    )
    with pytest.raises(DBAPIError, match="cannot be restored"):
        conn.execute(
            text("UPDATE storage.stored_object SET deleted_at = NULL WHERE id = :i"), {"i": obj}
        )


def test_a_verdict_names_its_engine_and_a_block_its_reason(conn: Connection) -> None:
    obj = upload(conn, ORG_A)
    act_as(conn, "utinix_worker", ORG_A, ["scanner"])
    verdict = (
        "UPDATE storage.stored_object SET scan_status = 'blocked', scanned_at = now(), "
        "scan_engine = :e, scan_reason = :r WHERE id = :i"
    )
    for engine, reason in (
        (None, "malware"),  # no engine
        ("clamav:1.4/27512", None),  # a block without a reason
        ("clamav:1.4/27512", "looked odd"),  # not a known reason
    ):
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(text(verdict), {"i": obj, "e": engine, "r": reason})
    conn.execute(text(verdict), {"i": obj, "e": "clamav:1.4/27512", "r": "encrypted"})
    with pytest.raises(DBAPIError, match="verdict is final"):
        conn.execute(
            text("UPDATE storage.stored_object SET scan_reason = 'policy' WHERE id = :i"),
            {"i": obj},
        )


def test_only_the_scanner_explains_a_verdict(conn: Connection) -> None:
    obj = upload(conn, ORG_A)
    act_as(conn, "utinix_worker", ORG_A)
    with pytest.raises(DBAPIError, match="only the scanner"):
        conn.execute(
            text("UPDATE storage.stored_object SET scan_engine = 'x' WHERE id = :i"), {"i": obj}
        )
