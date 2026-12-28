"""Running headers and footers are dropped after normalization, and only those."""

from __future__ import annotations

from datetime import date

from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    IngestionDeps,
    IngestionError,
    ParsedDocument,
    ingest_object,
)
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.lens.internal.normalize import clean_text, normalize_document
from utinix.lens.internal.registry import ExtractorRegistry
from utinix.lens.ports import IngestionJob, JobState

LOREM = (
    "The distribution company revises the retail supply tariff each year after a public "
    "hearing. Domestic consumers are billed in slabs and the fixed charge depends on the "
    "contracted load."
)


def _doc(blocks: list[Block], pages: int) -> ParsedDocument:
    return ParsedDocument(
        meta=DocumentMeta(title="", media_type="application/pdf", page_count=pages),
        blocks=tuple(blocks),
    )


def _para(text: str, page: int) -> Block:
    return Block(BlockKind.PARAGRAPH, text, page)


class _Pdf:
    def __init__(self, result: ParsedDocument | IngestionError) -> None:
        self._result = result

    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({"application/pdf"})

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        del payload, meta
        if isinstance(self._result, IngestionError):
            raise self._result
        return self._result


async def test_pdf_running_headers_and_footers_dropped() -> None:
    blocks: list[Block] = []
    for n in range(1, 6):
        blocks += [
            _para("ACME POWER DISTRIBUTION CIRCULAR", n),
            _para(f"Body of page {n}: {LOREM}", n),
            _para(f"Page {n} of 5", n),
        ]
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": b"%PDF-1.7 body"}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=ExtractorRegistry((_Pdf(_doc(blocks, 5)),)),
        today=lambda: date(2026, 12, 22),
    )
    job = IngestionJob(
        job_id="j1",
        collection_id="c1",
        object_ref="o1",
        doc_family_id="fam1",
        state=JobState.PENDING,
        filename="run.pdf",
    )
    await deps.jobs.create(job, idempotency_key="k-run")
    result = await ingest_object(deps, job)
    assert result.state is JobState.SUCCEEDED
    assert isinstance(deps.chunks, FakeChunkStore)
    text = " ".join(chunk.text for chunk in deps.chunks.stored_chunks())
    assert "ACME POWER" not in text
    assert "of 5" not in text
    assert "Body of page 3" in text


def test_running_line_detection_keeps_lines_that_differ_in_real_numbers() -> None:
    blocks: list[Block] = []
    for page in range(1, 6):
        blocks += [
            _para("ACME POWER DISTRIBUTION", page),
            _para(f"ANNEXURE - {page}", page),
            _para(f"Body {page}. {LOREM}", page),
            _para(f"Total energy charge Rs. {page * 1234}.50 for feeder {page}", page),
            _para(f"Page {page} of 5", page),
        ]
    document, dropped = normalize_document(_doc(blocks, 5))
    texts = [b.text for b in document.blocks]
    assert dropped == 10, texts  # the constant header and the page numbers only
    assert "ANNEXURE - 3" in texts
    assert "Total energy charge Rs. 3702.50 for feeder 3" in texts


def test_hyphenation_in_text_and_running_lines_after_normalization() -> None:
    assert clean_text("distri-\nbution") == "distribution"
    assert clean_text("north-\nSouth") == "north-South"  # a capital: a real hyphen, kept
    blocks: list[Block] = []
    for page in range(1, 6):
        header = "ACME  POWER \ufb01LE" if page % 2 else "ACME POWER fiLE"  # spacing, ligature
        blocks += [
            _para(header, page),
            _para(f"Body {page} {LOREM}", page),
            _para(f"Page {page}", page),
        ]
    document, dropped = normalize_document(_doc(blocks, 5))
    assert dropped == 10
    assert all(b.text.startswith("Body") for b in document.blocks)


def test_a_short_line_on_two_of_three_pages_is_content_not_a_running_line() -> None:
    fixed = "Fixed charge Rs. 150 per kW per month"
    blocks = [
        _para("ACME POWER DISTRIBUTION", 1),
        _para(fixed, 1),
        _para(f"Body 1 {LOREM}", 1),
        _para("ACME POWER DISTRIBUTION", 2),
        _para(fixed, 2),
        _para(f"Body 2 {LOREM}", 2),
        _para("ACME POWER DISTRIBUTION", 3),
        _para("Closing remarks for the year", 3),
        _para(f"Body 3 {LOREM}", 3),
    ]
    document, dropped = normalize_document(_doc(blocks, 3))
    texts = [b.text for b in document.blocks]
    assert texts.count(fixed) == 2  # on 2 of 3 pages: kept
    assert "ACME POWER DISTRIBUTION" not in texts  # on 3 of 3 pages: dropped
    assert dropped == 3
