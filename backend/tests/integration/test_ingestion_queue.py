"""Migration 0007: the ingestion job queue (claim, backoff, fail, reaper, ownership)."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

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


def test_queue_claims_once_retries_with_backoff_and_then_fails(conn: Connection) -> None:
    job, _ = seed_job(conn)
    conn.execute(
        text("UPDATE knowledge.ingestion_job SET max_attempts = 2 WHERE id = :j"), {"j": job}
    )
    act_as(conn, "utinix_worker", [])

    def claim(worker: str) -> list[uuid.UUID]:
        q = "SELECT id FROM knowledge.claim_ingestion_job(:w)"
        return list(conn.execute(text(q), {"w": worker}).scalars())

    def fail(worker: str) -> str | None:
        q = "SELECT knowledge.fail_ingestion_job(:j, :w, 'ocr_timeout')"
        return conn.execute(text(q), {"j": job, "w": worker}).scalar_one()

    assert job in claim("w1")
    assert job not in claim("w2")  # already running
    assert fail("w2") is None  # not the owner
    assert fail("w1") == "queued"
    assert job not in claim("w1")  # backing off
    conn.execute(
        text("UPDATE knowledge.ingestion_job SET run_after = now() WHERE id = :j"), {"j": job}
    )
    assert job in claim("w1")
    assert fail("w1") == "failed"


def test_reaper_requeues_a_lost_worker_and_complete_needs_ownership(conn: Connection) -> None:
    job, ver = seed_job(conn)
    act_as(conn, "utinix_worker", [])
    conn.execute(text("SELECT * FROM knowledge.claim_ingestion_job('w1')"))
    conn.execute(
        text("UPDATE knowledge.ingestion_job SET locked_at = now() - interval '1 hour' "
             "WHERE id = :j"),
        {"j": job},
    )  # fmt: skip
    reaped = conn.execute(
        text("SELECT knowledge.reap_stale_ingestion_jobs(interval '15 minutes')")
    ).scalar_one()
    assert reaped >= 1
    done = conn.execute(
        text("SELECT knowledge.complete_ingestion_job(:j, 'w1', :v, 3)"), {"j": job, "v": ver}
    ).scalar_one()
    assert done is False  # w1 lost the job; it must roll back its writes


def test_bad_error_code_is_rejected(conn: Connection) -> None:
    job, _ = seed_job(conn)
    act_as(conn, "utinix_worker", [])
    conn.execute(text("SELECT * FROM knowledge.claim_ingestion_job('w1')"))
    with pytest.raises(DBAPIError):
        conn.execute(
            text("SELECT knowledge.fail_ingestion_job(:j, 'w1', 'Leave rules page 3 failed')"),
            {"j": job},
        )
