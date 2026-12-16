"""The retrieval contract (ADR 0006) on the fake. The Postgres adapter runs the same cases later."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from utinix.vault.fakes import FakeChunk, FakeRetrieval, Status
from utinix.vault.ports import RetrievalScope

ORG, OTHER_ORG = uuid.uuid4(), uuid.uuid4()
JAN, JUL, NOW = (datetime(2026, m, 1, tzinfo=UTC) for m in (1, 7, 12))
HR = RetrievalScope(org_id=ORG, groups=frozenset({"HR-CO"}))


def chunk(
    content: str,
    audience: set[str],
    *,
    org: uuid.UUID = ORG,
    status: Status = "effective",
    valid: tuple[datetime, datetime | None] = (JAN, None),
) -> FakeChunk:
    return FakeChunk(
        chunk_id=uuid.uuid4(),
        org_id=org,
        document_version_id=uuid.uuid4(),
        content=content,
        embedding=(1.0, 0.0),
        audience=frozenset(audience),
        status=status,
        valid_from=valid[0],
        valid_to=valid[1],
    )


async def ask(store: FakeRetrieval, scope: RetrievalScope = HR, as_of: datetime = NOW) -> set[str]:
    return {r.content for r in await store.retrieve(scope, "leave rules", (1.0, 0.0), as_of)}


async def test_returns_only_chunks_sharing_a_group() -> None:
    store = FakeRetrieval([chunk("hr leave rules", {"HR-CO"}), chunk("vigilance leave", {"VIG"})])
    assert await ask(store) == {"hr leave rules"}


async def test_unknown_or_empty_groups_match_nothing() -> None:
    store = FakeRetrieval([chunk("hr leave rules", {"HR-CO"})])
    assert await ask(store, RetrievalScope(ORG, frozenset({"NO-SUCH-GROUP"}))) == set()
    assert await ask(store, RetrievalScope(ORG, frozenset())) == set()


async def test_other_org_is_invisible() -> None:
    store = FakeRetrieval([chunk("other org leave rules", {"HR-CO"}, org=OTHER_ORG)])
    assert await ask(store) == set()


async def test_only_effective_versions_in_force_at_as_of_are_returned() -> None:
    store = FakeRetrieval(
        [
            chunk("old leave rules", {"HR-CO"}, valid=(JAN, JUL)),
            chunk("new leave rules", {"HR-CO"}, valid=(JUL, None)),
            chunk("draft leave rules", {"HR-CO"}, status="draft"),
            chunk("withdrawn leave rules", {"HR-CO"}, status="withdrawn"),
        ]
    )
    assert await ask(store) == {"new leave rules"}
    assert await ask(store, as_of=datetime(2026, 3, 1, tzinfo=UTC)) == {"old leave rules"}


async def test_storage_error_fails_closed() -> None:
    store = FakeRetrieval([chunk("hr leave rules", {"HR-CO"})], broken=True)
    assert await ask(store) == set()


async def test_naive_as_of_is_rejected_before_any_query() -> None:
    store = FakeRetrieval([chunk("hr leave rules", {"HR-CO"})])
    with pytest.raises(ValueError, match="timezone-aware"):
        await store.retrieve(HR, "leave", (1.0, 0.0), datetime(2026, 12, 1))  # noqa: DTZ001


async def test_lexical_and_dense_hits_are_fused_by_rank() -> None:
    both = chunk("leave rules", {"HR-CO"})
    dense_only = replace(chunk("pension", {"HR-CO"}), embedding=(0.9, 0.1))
    store = FakeRetrieval([dense_only, both])
    results = await store.retrieve(HR, "leave rules", (1.0, 0.0), NOW, k=2)
    assert [r.content for r in results] == ["leave rules", "pension"]
    assert results[0].score > results[1].score
