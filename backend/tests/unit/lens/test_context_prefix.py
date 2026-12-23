"""Each chunk is embedded with its title and breadcrumb; what is stored is the raw span."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from utinix.lens.api import IngestionDeps, default_registry, ingest_object
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.lens.internal.chunks import (
    CRUMB_SEPARATOR,
    MAX_HEADER_CHARS,
    Chunk,
    chunk_document,
)
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, Span, as_masked
from utinix.lens.ports import Embedding, IngestionJob, JobState


def _chunk(text: str, crumb: tuple[str, ...]) -> Chunk:
    return Chunk(ordinal=0, text=text, breadcrumb=crumb, page=1, span=Span(0, len(text)))


def test_with_context_title_once() -> None:
    chunk = _chunk("body", ("Order", "3 Tariffs"))
    assert chunk.embed_text("Order") == "Order \u203a 3 Tariffs\n\nbody"
    assert _chunk("body", ()).embed_text("") == "body"


def test_context_header_keeps_the_most_specific_levels() -> None:
    crumb = ("Part I", "Chapter 2", "3", "3.2", "3.2.1", "3.2.1.4")
    header = _chunk("Body.", crumb).embed_text("Order").split("\n")[0]
    assert header == CRUMB_SEPARATOR.join(["Order", "3", "3.2", "3.2.1", "3.2.1.4"])


def test_a_very_long_header_is_capped_and_the_body_is_whole() -> None:
    text = _chunk("Body.", ("x" * 5000,)).embed_text("T")
    header, body = text.split("\n\n")
    assert len(header) <= MAX_HEADER_CHARS
    assert body == "Body."


def test_the_stored_text_is_the_raw_span_of_the_document() -> None:
    document = as_masked(
        meta=DocumentMeta(title="Order", media_type="text/plain"),
        blocks=(
            Block(BlockKind.HEADING, "3 Tariffs", path=("3 Tariffs",)),
            Block(BlockKind.PARAGRAPH, "Slab rates apply. " * 200, path=("3 Tariffs",)),
        ),
        redaction_count=0,
    )
    chunks = chunk_document(document, target_chars=300, overlap_chars=50)
    assert len(chunks) > 1
    text = document.text()
    for chunk in chunks:
        assert chunk.text == text[chunk.span.start : chunk.span.end]


async def test_the_embedder_sees_the_header_and_the_store_gets_the_raw_text() -> None:
    seen: list[str] = []

    class _Recording:
        async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
            seen.extend(texts)
            return await FakeEmbedder().embed(texts)

    store = FakeChunkStore()
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": b"# Tariff Order\n\nSlab rates apply."}),
        mask=FakeMask(),
        embedder=_Recording(),
        chunks=store,
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
        today=lambda: date(2026, 12, 22),
    )
    job = IngestionJob(
        job_id="j1",
        collection_id="c1",
        object_ref="o1",
        doc_family_id="f1",
        state=JobState.PENDING,
        filename="order.md",
    )
    await ingest_object(deps, job)
    stored = store.stored_chunks()
    assert stored
    for chunk, embedded in zip(stored, seen, strict=True):
        assert embedded.endswith(chunk.text)
        assert embedded != chunk.text or not chunk.breadcrumb
        assert "\u203a" not in chunk.text
