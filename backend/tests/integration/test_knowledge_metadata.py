"""Migration 0006: admin metadata access without chunks, four-eyes approval, no secrets."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

pytestmark = pytest.mark.integration

ORG = uuid.uuid4()


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def act_as(conn: Connection, role: str, roles: list[str], user: uuid.UUID | None = None) -> None:
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
        {"o": ORG, "u": user or uuid.uuid4(), "r": roles},
    )


def seed_job(conn: Connection) -> tuple[uuid.UUID, uuid.UUID]:
    """A collection, a document, a clean object and a queued job; returns (job, version)."""
    col, doc, ver = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    sha = hashlib.sha256(col.bytes).hexdigest()
    conn.execute(
        text("INSERT INTO knowledge.collection (id, org_id, name, privacy_class) "
             "VALUES (:c, :o, :n, 'ORG')"),
        {"c": col, "o": ORG, "n": f"HR rules {col}"},
    )  # fmt: skip
    conn.execute(
        text("INSERT INTO knowledge.document (id, org_id, collection_id, title) "
             "VALUES (:d, :o, :c, 'Leave rules')"),
        {"d": doc, "o": ORG, "c": col},
    )  # fmt: skip
    conn.execute(
        text("INSERT INTO knowledge.document_version (id, org_id, document_id, version_no, "
             "status, valid, uploaded_by) VALUES (:v, :o, :d, 1, 'draft', "
             "tstzrange(now(), NULL), :u)"),
        {"v": ver, "o": ORG, "d": doc, "u": uuid.uuid4()},
    )  # fmt: skip
    obj = conn.execute(
        text("INSERT INTO storage.stored_object (org_id, bucket, object_key, sha256, size_bytes, "
             "sniffed_mime, scan_status, scanned_at, scan_engine, privacy_class) "
             "VALUES (:o, 'ut-documents', :k, :s, 1, 'application/pdf', 'clean', now(), "
             "'clamav:1.4', 'ORG') RETURNING id"),
        {"o": ORG, "s": sha, "k": f"sha256/{sha[:2]}/{sha[2:4]}/{sha}"},
    ).scalar_one()  # fmt: skip
    job = conn.execute(
        text("INSERT INTO knowledge.ingestion_job (org_id, document_id, object_id) "
             "VALUES (:o, :d, :b) RETURNING id"),
        {"o": ORG, "d": doc, "b": obj},
    ).scalar_one()  # fmt: skip
    return job, ver


def test_admin_reads_metadata_but_never_chunks(conn: Connection) -> None:
    seed_job(conn)
    act_as(conn, "utinix_api", ["knowledge_owner"])
    assert conn.execute(text("SELECT count(*) FROM knowledge.document")).scalar_one() >= 1
    assert conn.execute(text("SELECT count(*) FROM knowledge.ingestion_job")).scalar_one() >= 1
    for table in ("chunk", "clause"):
        conn.execute(text("SAVEPOINT s"))
        with pytest.raises(ProgrammingError, match="permission denied"):
            conn.execute(text(f"SELECT count(*) FROM knowledge.{table}"))  # noqa: S608 - constant names
        conn.execute(text("ROLLBACK TO SAVEPOINT s"))


def test_member_sees_no_metadata(conn: Connection) -> None:
    seed_job(conn)
    act_as(conn, "utinix_api", ["member"])
    assert conn.execute(text("SELECT count(*) FROM knowledge.document")).scalar_one() == 0


def test_uploader_cannot_approve_own_version(conn: Connection) -> None:
    _, ver = seed_job(conn)
    uploader = conn.execute(
        text("SELECT uploaded_by FROM knowledge.document_version WHERE id = :v"), {"v": ver}
    ).scalar_one()
    act_as(conn, "utinix_api", ["knowledge_owner"], user=uploader)
    with pytest.raises(IntegrityError):
        conn.execute(
            text("UPDATE knowledge.document_version SET approved_by = :u, approved_at = now() "
                 "WHERE id = :v"),
            {"u": uploader, "v": ver},
        )  # fmt: skip


def test_source_config_refuses_secrets(conn: Connection) -> None:
    job, _ = seed_job(conn)
    col = conn.execute(
        text("SELECT d.collection_id FROM knowledge.ingestion_job j "
             "JOIN knowledge.document d ON d.id = j.document_id WHERE j.id = :j"),
        {"j": job},
    ).scalar_one()  # fmt: skip
    with pytest.raises(IntegrityError):
        conn.execute(
            text("INSERT INTO knowledge.collection_source (org_id, collection_id, kind, config) "
                 "VALUES (:o, :c, 'smb', '{\"path\": \"//fs/hr\", \"password\": \"x\"}')"),
            {"o": ORG, "c": col},
        )  # fmt: skip
