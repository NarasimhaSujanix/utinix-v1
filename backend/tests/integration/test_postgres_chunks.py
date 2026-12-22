"""`PostgresChunkRepository` as a worker-only login: atomic supersession, RLS, copy consistency."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import create_chunk_repository, create_retrieval
from utinix.vault.ports import NewChunk, RetrievalScope

pytestmark = pytest.mark.integration

JAN, JUL, NOW = (datetime(2026, m, 1, tzinfo=UTC) for m in (1, 7, 12))
DENSE = [1.0] + [0.0] * 1023


def chunk(content: str) -> NewChunk:
    return NewChunk(
        content=content, embedding=DENSE, audience=frozenset({"HR-CO"}), clause_key="4.2"
    )


@pytest.fixture
def document(migrated_engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    org, col, doc = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with migrated_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO knowledge.collection VALUES (:c, :o, :n, 'ORG')"),
            {"c": col, "o": org, "n": f"c-{col}"},
        )
        conn.execute(
            text(
                "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
                "VALUES (:d, :o, :c, 'Leave rules')"
            ),
            {"d": doc, "o": org, "c": col},
        )
    return org, doc


async def test_publish_supersedes_atomically_and_retrieval_follows(
    worker_engine: AsyncEngine, api_engine: AsyncEngine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    repo = create_chunk_repository(worker_engine)
    await repo.publish_version(org, doc, [chunk("leave rules v1")], JAN)
    await repo.publish_version(org, doc, [chunk("leave rules v2")], JUL)

    port, scope = create_retrieval(api_engine), RetrievalScope(org, frozenset({"HR-CO"}))
    now = {r.content for r in await port.retrieve(scope, "leave rules", DENSE, NOW)}
    march = datetime(2026, 3, 1, tzinfo=UTC)
    before = {r.content for r in await port.retrieve(scope, "leave rules", DENSE, march)}
    assert (now, before) == ({"leave rules v2"}, {"leave rules v1"})


async def test_chunk_copies_match_their_version_and_clause(
    worker_engine: AsyncEngine, migrated_engine: Engine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    repo = create_chunk_repository(worker_engine)
    for start in (JAN, JUL):
        await repo.publish_version(org, doc, [chunk("a"), chunk("b")], start)
    with migrated_engine.connect() as conn:
        mismatched = conn.execute(
            text(
                "SELECT count(*) FROM knowledge.chunk c "
                "JOIN knowledge.document_version v ON v.id = c.document_version_id "
                "LEFT JOIN knowledge.clause k ON k.id = c.clause_id "
                "WHERE v.document_id = :d AND (c.status <> v.status OR c.valid <> v.valid "
                "OR (k.id IS NOT NULL AND (c.status <> k.status OR c.valid <> k.valid)))"
            ),
            {"d": doc},
        ).scalar_one()
    assert mismatched == 0


async def test_backdated_version_is_rejected_and_nothing_changes(
    worker_engine: AsyncEngine, migrated_engine: Engine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    repo = create_chunk_repository(worker_engine)
    await repo.publish_version(org, doc, [chunk("v1")], JUL)
    with pytest.raises(ValueError, match="after the current version"):
        await repo.publish_version(org, doc, [chunk("v0")], JAN)
    with migrated_engine.connect() as conn:
        versions = conn.execute(
            text("SELECT count(*) FROM knowledge.document_version WHERE document_id = :d"),
            {"d": doc},
        ).scalar_one()
    assert versions == 1


async def test_worker_cannot_publish_into_another_orgs_document(
    worker_engine: AsyncEngine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    _, doc = document
    with pytest.raises(LookupError):
        await create_chunk_repository(worker_engine).publish_version(
            uuid.uuid4(), doc, [chunk("x")], JAN
        )


async def test_publish_stores_page_and_breadcrumb(
    worker_engine: AsyncEngine, api_engine: AsyncEngine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    paged = NewChunk(
        content="leave rules",
        embedding=DENSE,
        audience=frozenset({"HR-CO"}),
        page_start=5,
        page_end=5,
        breadcrumb=("Policy", "3 Leave"),
    )
    await create_chunk_repository(worker_engine).publish_version(
        org, doc, [paged, chunk("leave rules plain")], JAN
    )
    scope = RetrievalScope(org, frozenset({"HR-CO"}))
    hits = await create_retrieval(api_engine).retrieve(scope, "leave rules", DENSE, NOW)
    found = {h.content: (h.page_start, h.page_end, h.breadcrumb) for h in hits}
    assert found == {
        "leave rules": (5, 5, ("Policy", "3 Leave")),
        "leave rules plain": (None, None, ()),
    }


IST = timezone(timedelta(hours=5, minutes=30))
APR_1_IST = datetime(2026, 4, 1, tzinfo=IST)


async def _seen(api_engine: AsyncEngine, org: uuid.UUID, as_of: datetime) -> set[str]:
    scope = RetrievalScope(org, frozenset({"HR-CO"}))
    found = await create_retrieval(api_engine).retrieve(scope, "rules", DENSE, as_of)
    return {r.content for r in found}


async def test_effective_to_is_inclusive_in_ist(
    worker_engine: AsyncEngine, api_engine: AsyncEngine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    repo = create_chunk_repository(worker_engine)
    # effective_to = 31 March (last day in force) -> the bound is 00:00 IST on 1 April.
    await repo.publish_version(org, doc, [chunk("rules")], JAN, effective_to=APR_1_IST)
    last_minute = datetime(2026, 3, 31, 23, 59, tzinfo=IST)
    assert await _seen(api_engine, org, last_minute) == {"rules"}
    assert await _seen(api_engine, org, APR_1_IST) == set()


async def test_new_version_truncates_a_bounded_current_version(
    worker_engine: AsyncEngine, api_engine: AsyncEngine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    repo = create_chunk_repository(worker_engine)
    await repo.publish_version(org, doc, [chunk("rules v1")], JAN, effective_to=JUL)
    march = datetime(2026, 3, 1, tzinfo=UTC)
    await repo.publish_version(org, doc, [chunk("rules v2")], march)
    assert await _seen(api_engine, org, datetime(2026, 2, 1, tzinfo=UTC)) == {"rules v1"}
    assert await _seen(api_engine, org, datetime(2026, 4, 1, tzinfo=UTC)) == {"rules v2"}
    assert await _seen(api_engine, org, JUL) == {"rules v2"}


async def test_window_end_must_follow_start(
    worker_engine: AsyncEngine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    repo = create_chunk_repository(worker_engine)
    with pytest.raises(ValueError, match="effective_to"):
        await repo.publish_version(org, doc, [chunk("x")], JUL, effective_to=JAN)


async def test_backdated_publish_against_a_bounded_current_version_is_rejected(
    worker_engine: AsyncEngine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    repo = create_chunk_repository(worker_engine)
    await repo.publish_version(
        org, doc, [chunk("v1")], datetime(2026, 3, 1, tzinfo=UTC), effective_to=JUL
    )
    with pytest.raises(ValueError, match="after the current version"):
        await repo.publish_version(org, doc, [chunk("v0")], JAN)
