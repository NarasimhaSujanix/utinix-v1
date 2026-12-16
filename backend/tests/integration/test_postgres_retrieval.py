"""`PostgresRetrieval` honours the `FakeRetrieval` contract (ADR 0006), as an API-only role."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import create_engine, create_retrieval
from utinix.vault.ports import RetrievalPort, RetrievalScope

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 1, tzinfo=UTC)
DENSE = [1.0] + [0.0] * 1023


@pytest.fixture
def org(migrated_engine: Engine) -> uuid.UUID:
    """A fresh org per test with committed chunks, so the adapter's own connection sees them."""
    org_id = uuid.uuid4()
    rows = [
        ("hr leave rules", ["HR-CO"], "effective", "[2026-01-01,)"),
        ("vigilance leave rules", ["VIG"], "effective", "[2026-01-01,)"),
        ("old leave rules", ["HR-CO"], "effective", "[2026-01-01,2026-07-01)"),
        ("draft leave rules", ["HR-CO"], "draft", "[2026-01-01,)"),
    ]
    with migrated_engine.begin() as conn:
        col, doc, ver = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        conn.execute(
            text("INSERT INTO knowledge.collection VALUES (:c, :o, :n, 'ORG')"),
            {"c": col, "o": org_id, "n": f"c-{col}"},
        )
        conn.execute(
            text(
                "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
                "VALUES (:d, :o, :c, 't')"
            ),
            {"d": doc, "o": org_id, "c": col},
        )
        conn.execute(
            text(
                "INSERT INTO knowledge.document_version (id, org_id, document_id, version_no, "
                "status, valid) VALUES (:v, :o, :d, 1, 'effective', '[2026-01-01,)')"
            ),
            {"v": ver, "o": org_id, "d": doc},
        )
        for ordinal, (content, audience, status, valid) in enumerate(rows):
            conn.execute(
                text(
                    "INSERT INTO knowledge.chunk (id, org_id, document_version_id, ordinal, "
                    "audience, status, valid, content, embedding) VALUES (:id, :o, :v, :n, :a, "
                    ":s, :r, :c, CAST(:e AS vector))"
                ),
                {
                    "id": uuid.uuid4(),
                    "o": org_id,
                    "v": ver,
                    "n": ordinal,
                    "a": audience,
                    "s": status,
                    "r": valid,
                    "c": content,
                    "e": str(DENSE),
                },
            )
    return org_id


async def ask(
    port: RetrievalPort, org: uuid.UUID, groups: set[str], as_of: datetime = NOW
) -> set[str]:
    scope = RetrievalScope(org_id=org, groups=frozenset(groups))
    return {r.content for r in await port.retrieve(scope, "leave rules", DENSE, as_of)}


async def test_returns_only_the_callers_current_effective_chunks(
    api_engine: AsyncEngine, org: uuid.UUID
) -> None:
    port = create_retrieval(api_engine)
    assert await ask(port, org, {"HR-CO"}) == {"hr leave rules"}
    march = datetime(2026, 3, 1, tzinfo=UTC)
    assert await ask(port, org, {"HR-CO"}, march) == {"hr leave rules", "old leave rules"}


async def test_unknown_empty_or_other_org_scope_returns_nothing(
    api_engine: AsyncEngine, org: uuid.UUID
) -> None:
    port = create_retrieval(api_engine)
    assert await ask(port, org, {"NO-SUCH-GROUP"}) == set()
    assert await ask(port, org, set()) == set()
    assert await ask(port, uuid.uuid4(), {"HR-CO"}) == set()


async def test_storage_failure_fails_closed(api_url: str, org: uuid.UUID) -> None:
    broken = create_engine(make_url(api_url).set(database="no_such_db").render_as_string(False))
    try:
        assert await ask(create_retrieval(broken), org, {"HR-CO"}) == set()
    finally:
        await broken.dispose()


async def test_caller_bugs_raise_before_any_query(api_engine: AsyncEngine, org: uuid.UUID) -> None:
    port = create_retrieval(api_engine)
    scope = RetrievalScope(org_id=org, groups=frozenset({"HR-CO"}))
    with pytest.raises(ValueError, match="timezone-aware"):
        await port.retrieve(scope, "leave", DENSE, datetime(2026, 12, 1))  # noqa: DTZ001
    with pytest.raises(ValueError, match="1024 dimensions"):
        await port.retrieve(scope, "leave", [1.0, 0.0], NOW)
