"""Publishing contract on the fake (ADR 0006 point 6). The Postgres adapter runs the same cases."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from utinix.vault.fakes import FakeChunkRepository, FakeRetrieval
from utinix.vault.ports import NewChunk, RetrievalScope

ORG, DOC = uuid.uuid4(), uuid.uuid4()
JAN, JUL, NOW = (datetime(2026, m, 1, tzinfo=UTC) for m in (1, 7, 12))
HR = RetrievalScope(ORG, frozenset({"HR-CO"}))


def chunk(content: str, audience: frozenset[str] = frozenset({"HR-CO"})) -> NewChunk:
    return NewChunk(content=content, embedding=(1.0, 0.0), audience=audience, clause_key="4.2")


async def seen(store: FakeRetrieval, as_of: datetime) -> set[str]:
    return {r.content for r in await store.retrieve(HR, "leave", (1.0, 0.0), as_of)}


async def test_new_version_supersedes_the_old_one_at_its_start() -> None:
    store = FakeRetrieval()
    repo = FakeChunkRepository(store, documents={DOC: ORG})
    await repo.publish_version(ORG, DOC, [chunk("leave v1")], JAN)
    await repo.publish_version(ORG, DOC, [chunk("leave v2")], JUL)
    assert await seen(store, NOW) == {"leave v2"}
    assert await seen(store, datetime(2026, 3, 1, tzinfo=UTC)) == {"leave v1"}


async def test_backdated_or_same_start_version_is_rejected() -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    await repo.publish_version(ORG, DOC, [chunk("leave v1")], JUL)
    with pytest.raises(ValueError, match="after the current version"):
        await repo.publish_version(ORG, DOC, [chunk("leave v0")], JAN)


async def test_other_orgs_document_is_not_found() -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    with pytest.raises(LookupError):
        await repo.publish_version(uuid.uuid4(), DOC, [chunk("x")], JAN)


BAD_AUDIENCES: list[frozenset[str]] = [frozenset(), frozenset({""}), frozenset({"HR-CO,VIG"})]


@pytest.mark.parametrize("audience", BAD_AUDIENCES)
async def test_bad_audience_is_rejected(audience: frozenset[str]) -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    with pytest.raises(ValueError, match="audience"):
        await repo.publish_version(ORG, DOC, [chunk("x", audience)], JAN)


async def test_empty_version_and_naive_time_are_rejected() -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    with pytest.raises(ValueError, match="at least one chunk"):
        await repo.publish_version(ORG, DOC, [], JAN)
    with pytest.raises(ValueError, match="timezone-aware"):
        await repo.publish_version(ORG, DOC, [chunk("x")], datetime(2026, 1, 1))  # noqa: DTZ001
