"""The answer path names a source from Vault's own search result (0029), no manifest."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from utinix.api.wiring import ManifestSources, VaultRetriever
from utinix.cortex.fakes import FakeEmbedder, FakeReranker
from utinix.vault.fakes import FakeChunk, FakeRetrieval
from utinix.weave.api import Lane

ORG = uuid4()
START = datetime(2026, 1, 1, tzinfo=UTC)


def _chunk(content: str, *, document_id: UUID | None, title: str | None) -> FakeChunk:
    return FakeChunk(
        chunk_id=uuid4(), org_id=ORG, document_version_id=uuid4(), content=content,
        embedding=tuple([1.0] + [0.0] * 15), audience=frozenset({"all-staff"}),
        status="effective", valid_from=START, document_id=document_id, title=title,
    )  # fmt: skip


def _retriever(chunks: list[FakeChunk], tmp_path: Path) -> VaultRetriever:
    return VaultRetriever(
        retrieval=FakeRetrieval(chunks=chunks),
        embedder=FakeEmbedder(),
        reranker=FakeReranker(),
        sources=ManifestSources(tmp_path / "no-manifest.json"),  # missing: a production server
        org_id=ORG,
    )


async def test_a_chunk_titled_by_vault_is_cited_without_a_manifest(tmp_path: Path) -> None:
    doc = uuid4()
    retriever = _retriever(
        [_chunk("report every accident within 2 hours", document_id=doc, title="Safety Rules")],
        tmp_path,
    )
    [hit] = await retriever.retrieve(
        query="report accident", lane=Lane.POLICY, user_hash=b"\0" * 32,
        groups=frozenset({"all-staff"}), collections=frozenset(),
    )  # fmt: skip
    assert (hit.title, hit.doc_id) == ("Safety Rules", str(doc))


async def test_a_chunk_with_no_title_anywhere_is_still_dropped(tmp_path: Path) -> None:
    """Fail closed: nothing uncitable reaches the model."""
    retriever = _retriever(
        [_chunk("report every accident within 2 hours", document_id=None, title=None)], tmp_path
    )
    hits = await retriever.retrieve(
        query="report accident", lane=Lane.POLICY, user_hash=b"\0" * 32,
        groups=frozenset({"all-staff"}), collections=frozenset(),
    )  # fmt: skip
    assert hits == []
