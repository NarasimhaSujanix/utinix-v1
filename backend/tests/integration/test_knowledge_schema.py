"""Knowledge schema rules that live in the database, checked on a real Postgres (ADR 0006, 0013)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.integration

MANAGED_SCHEMAS = (
    "knowledge",
    "ops",
    "identity",
    "storage",
    "conversation",
    "governance",
    "gateway",
    "assistant",
    "integration",
)
PRIVACY_CLASS = re.compile(r"^(PUB|ORG|PER|CPI|RST|AUD)\b")
ORG = uuid.uuid4()


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    """A connection whose writes are rolled back after each test."""
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


def _document_version(conn: Connection) -> tuple[uuid.UUID, uuid.UUID]:
    collection, document, version = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    conn.execute(
        text("INSERT INTO knowledge.collection VALUES (:c, :o, :n, 'ORG')"),
        {"c": collection, "o": ORG, "n": f"HR policies {collection}"},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
            "VALUES (:d, :o, :c, 'Leave rules')"
        ),
        {"d": document, "o": ORG, "c": collection},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.document_version (id, org_id, document_id, version_no, "
            "status, valid) VALUES (:v, :o, :d, 1, 'effective', '[2026-01-01,)')"
        ),
        {"v": version, "o": ORG, "d": document},
    )
    return document, version


def _clause(
    conn: Connection, document: uuid.UUID, version: uuid.UUID, status: str, valid: str
) -> None:
    conn.execute(
        text(
            "INSERT INTO knowledge.clause (id, org_id, document_id, document_version_id, "
            "clause_key, status, valid) VALUES (:id, :o, :d, :v, 'HR-LEAVE 4.2', :s, :r)"
        ),
        {"id": uuid.uuid4(), "o": ORG, "d": document, "v": version, "s": status, "r": valid},
    )


def test_every_column_has_a_privacy_class(conn: Connection) -> None:
    rows = conn.execute(
        text(
            "SELECT c.table_schema, c.table_name, c.column_name, "
            "col_description(format('%I.%I', c.table_schema, c.table_name)::regclass, "
            "c.ordinal_position) FROM information_schema.columns c "
            "WHERE c.table_schema = ANY(:schemas) AND NOT EXISTS (SELECT 1 FROM pg_inherits i "
            "WHERE i.inhrelid = format('%I.%I', c.table_schema, c.table_name)::regclass)"
        ),  # a partition's columns are described on its parent table
        {"schemas": list(MANAGED_SCHEMAS)},
    ).all()
    assert rows, "no managed tables found; did the migration run?"
    missing = [
        f"{s}.{t}.{c}"
        for s, t, c, comment in rows
        if not comment or not PRIVACY_CLASS.match(comment)
    ]
    assert not missing, f"columns without a privacy class comment: {missing}"


def test_supersession_allows_one_effective_clause_version_at_a_time(conn: Connection) -> None:
    document, version = _document_version(conn)
    _clause(conn, document, version, "effective", "[2026-01-01,2026-07-01)")
    _clause(conn, document, version, "effective", "[2026-07-01,)")  # adjacent: allowed
    _clause(conn, document, version, "superseded", "[2026-03-01,)")  # not effective: allowed

    with pytest.raises(IntegrityError, match="clause_one_effective_version"):
        _clause(conn, document, version, "effective", "[2026-06-01,2026-08-01)")


def test_chunk_without_audience_is_rejected(conn: Connection) -> None:
    _, version = _document_version(conn)
    with pytest.raises(IntegrityError, match="audience"):
        conn.execute(
            text(
                "INSERT INTO knowledge.chunk (id, org_id, document_version_id, ordinal, "
                "audience, status, valid, content) VALUES (:id, :o, :v, 0, '{}', "
                "'effective', '[2026-01-01,)', 'masked text')"
            ),
            {"id": uuid.uuid4(), "o": ORG, "v": version},
        )


def test_empty_validity_range_is_rejected(conn: Connection) -> None:
    document, version = _document_version(conn)
    with pytest.raises(IntegrityError, match="valid"):
        _clause(conn, document, version, "effective", "empty")
