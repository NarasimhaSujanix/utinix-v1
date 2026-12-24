"""Routing: the Lens parser table's resolve order, and which failures stop the chain."""

from __future__ import annotations

import io
import zipfile
from collections import defaultdict
from datetime import date

import pytest

from utinix.lens.api import (
    ROUTED_PARSERS,
    Block,
    BlockKind,
    DocumentMeta,
    ExtractorRegistry,
    IngestionDeps,
    IngestionError,
    PageFacts,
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
from utinix.lens.internal.detect import (
    DOCX_MEDIA_TYPE,
    PDF_MEDIA_TYPE,
    PPTX_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
)
from utinix.lens.internal.failures import FailureReason
from utinix.lens.ports import IngestionJob, JobState

EXPECTED_ORDER = {
    PDF_MEDIA_TYPE: ["docling", "pdfium", "pypdf"],
    DOCX_MEDIA_TYPE: ["docx", "docling"],
    PPTX_MEDIA_TYPE: ["docling", "pptx"],
    XLSX_MEDIA_TYPE: ["xlsx"],
    "application/xml": ["xml"],
    "application/json": ["json"],
    "text/plain": ["text"],
    "text/markdown": ["text"],
    "text/html": ["text"],
    "text/csv": ["tabular"],
    "text/tab-separated-values": ["tabular"],
}


def _order(*, docling: bool) -> dict[str, list[str]]:
    order: dict[str, list[str]] = defaultdict(list)
    for entry in ROUTED_PARSERS:
        if entry.name == "docling" and not docling:
            continue
        for media_type in sorted(entry.media_types):
            order[media_type].append(entry.name)
    return dict(order)


def test_every_media_type_resolves_in_the_designed_order() -> None:
    assert _order(docling=True) == EXPECTED_ORDER


def test_without_docling_the_rest_keep_their_order() -> None:
    expected = {
        media_type: [name for name in names if name != "docling"]
        for media_type, names in EXPECTED_ORDER.items()
    }
    assert _order(docling=False) == expected


def test_the_table_matches_what_each_extractor_really_claims() -> None:
    for entry in ROUTED_PARSERS:
        if entry.name == "docling":
            continue  # needs model weights; its claim is DOCLING_MEDIA_TYPES by construction
        assert entry.build().media_types == entry.media_types, entry.name


def test_untrusted_zip_and_pdf_parsers_are_sandboxed_and_light_ones_are_not() -> None:
    sandboxed = {entry.name for entry in ROUTED_PARSERS if entry.sandboxed}
    assert sandboxed == {"docx", "docling", "pypdf", "pdfium", "xlsx", "pptx"}


# ---- the pipeline: office containers, the token floor, final versus fall-through failures ----

OBJECT_REF = "o1"
LONG = "The distribution licensee shall publish the tariff schedule every year without delay."


class _Stub:
    def __init__(
        self, media_type: str, result: ParsedDocument | IngestionError, name: str = "stub"
    ) -> None:
        self._media_type = media_type
        self._result = result
        self.parser_name = name
        self.calls = 0

    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({self._media_type})

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        del payload, meta
        self.calls += 1
        if isinstance(self._result, IngestionError):
            raise self._result
        return self._result


def _doc(media_type: str, *blocks: Block, pages: tuple[PageFacts, ...] = ()) -> ParsedDocument:
    meta = DocumentMeta(title="", media_type=media_type, page_count=len(pages) or None)
    return ParsedDocument(meta=meta, blocks=blocks, pages=pages)


def _deps(payload: bytes, registry: ExtractorRegistry) -> IngestionDeps:
    return IngestionDeps(
        objects=FakeObjectStore({OBJECT_REF: payload}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=registry,
        today=lambda: date(2026, 12, 22),
    )


async def _run(deps: IngestionDeps, filename: str | None) -> IngestionJob:
    job = IngestionJob(
        job_id="j1",
        collection_id="c1",
        object_ref=OBJECT_REF,
        doc_family_id="fam1",
        state=JobState.PENDING,
        filename=filename,
    )
    await deps.jobs.create(job, idempotency_key="k1")
    return await ingest_object(deps, job)


def _stored(deps: IngestionDeps) -> int:
    assert isinstance(deps.chunks, FakeChunkStore)
    return len(deps.chunks.stored_chunks())


def _zip(**parts: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in parts.items():
            archive.writestr(name.replace("__", "/"), data)
    return buffer.getvalue()


async def test_an_unknown_opc_package_is_refused_and_never_expanded() -> None:
    stub = _Stub("application/zip", _doc("application/zip", Block(BlockKind.PARAGRAPH, LONG)))
    deps = _deps(
        _zip(**{"[Content_Types].xml": b"<Types/>", "Model": b"x"}), ExtractorRegistry((stub,))
    )
    result = await _run(deps, "report.pbix")
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert result.failure.reason is FailureReason.TYPE_NOT_ALLOWED
    assert result.failure.detail_code == "extension_not_allowed"  # the name alone refuses it
    assert stub.calls == 0


async def test_an_unknown_opc_package_with_no_name_is_refused_by_its_content() -> None:
    stub = _Stub("application/zip", _doc("application/zip", Block(BlockKind.PARAGRAPH, LONG)))
    deps = _deps(
        _zip(**{"[Content_Types].xml": b"<Types/>", "Model": b"x"}), ExtractorRegistry((stub,))
    )
    result = await _run(deps, None)
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert result.failure.reason is FailureReason.TYPE_NOT_ALLOWED
    assert result.failure.detail_code == "ooxml_variant"
    assert stub.calls == 0


async def test_a_text_document_under_the_token_floor_is_refused() -> None:
    deps = _deps(
        b"Tariff note.",
        ExtractorRegistry(
            (_Stub("text/plain", _doc("text/plain", Block(BlockKind.PARAGRAPH, "Tariff note."))),)
        ),
    )
    result = await _run(deps, "note.txt")
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert result.failure.detail_code == "too_few_tokens_per_page"
    assert _stored(deps) == 0


async def test_a_docx_that_normalization_thins_out_is_refused() -> None:
    """The page-number lines are dropped; with them the text is over the floor, without it under."""
    pages = tuple(PageFacts(page, 80, 0.0) for page in (1, 2, 3, 4))
    blocks = tuple(
        block
        for page, word in enumerate(("Alpha", "Beta", "Gamma", "Delta"), start=1)
        for block in (
            Block(BlockKind.PARAGRAPH, f"{word} stays.", page=page),
            Block(BlockKind.PARAGRAPH, f"Page {page} of 4", page=page),
        )
    )
    stub = _Stub(DOCX_MEDIA_TYPE, _doc(DOCX_MEDIA_TYPE, *blocks, pages=pages))
    deps = _deps(_zip(**{"word__document.xml": b"<w/>"}), ExtractorRegistry((stub,)))
    result = await _run(deps, "order.docx")
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert result.failure.detail_code == "too_few_tokens_per_page"
    assert _stored(deps) == 0


async def test_a_document_above_the_floor_still_succeeds() -> None:
    stub = _Stub("text/plain", _doc("text/plain", Block(BlockKind.PARAGRAPH, LONG)))
    deps = _deps(LONG.encode(), ExtractorRegistry((stub,)))
    result = await _run(deps, "note.txt")
    assert result.state is JobState.SUCCEEDED


@pytest.mark.parametrize(
    "failure",
    [
        IngestionError(FailureReason.CORRUPT, "pdf_parse_error"),
        IngestionError(FailureReason.EXTRACTION_FAILED, "parser_crashed"),
    ],
)
async def test_a_recoverable_failure_falls_through_to_the_next_extractor(
    failure: IngestionError,
) -> None:
    first = _Stub(PDF_MEDIA_TYPE, failure, "pypdf")
    second = _Stub(PDF_MEDIA_TYPE, _doc(PDF_MEDIA_TYPE, Block(BlockKind.PARAGRAPH, LONG)), "pdfium")
    deps = _deps(b"%PDF-1.7 body", ExtractorRegistry((first, second)))
    result = await _run(deps, "doc.pdf")
    assert (first.calls, second.calls) == (1, 1)
    assert result.state is JobState.SUCCEEDED


@pytest.mark.parametrize(
    "failure",
    [
        IngestionError(FailureReason.ENCRYPTED, "pdf_user_password"),
        IngestionError(FailureReason.TOO_LARGE, "pdf_too_many_pages"),
        IngestionError(FailureReason.UNSUPPORTED_TYPE, "xml_entity_declaration"),
        IngestionError(FailureReason.CORRUPT, "docx_bad_xml"),
        IngestionError(FailureReason.CORRUPT, "xlsx_entity_declaration"),
        IngestionError(FailureReason.CORRUPT, "pptx_entity_declaration"),
        IngestionError(FailureReason.TOO_LARGE, "parse_memory_cap"),  # a bomb: not retried
        IngestionError(FailureReason.EXTRACTION_FAILED, "parse_timeout"),  # no deadline left
    ],
)
async def test_a_final_failure_stops_the_chain_and_is_the_one_reported(
    failure: IngestionError,
) -> None:
    first = _Stub(PDF_MEDIA_TYPE, failure, "pypdf")
    second = _Stub(PDF_MEDIA_TYPE, _doc(PDF_MEDIA_TYPE, Block(BlockKind.PARAGRAPH, LONG)), "pdfium")
    deps = _deps(b"%PDF-1.7 body", ExtractorRegistry((first, second)))
    result = await _run(deps, "doc.pdf")
    assert (first.calls, second.calls) == (1, 0)
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert result.failure.reason is failure.reason
    assert result.failure.detail_code == failure.detail_code


async def test_a_docling_timeout_ends_the_chain_and_is_reported_as_parse_timeout() -> None:
    timeout = IngestionError(FailureReason.EXTRACTION_FAILED, "parse_timeout")
    docling = _Stub(PDF_MEDIA_TYPE, timeout, "docling")
    pypdf = _Stub(PDF_MEDIA_TYPE, _doc(PDF_MEDIA_TYPE, Block(BlockKind.PARAGRAPH, LONG)), "pypdf")
    deps = _deps(b"%PDF-1.7 body", ExtractorRegistry((docling, pypdf)))
    result = await _run(deps, "doc.pdf")
    assert (docling.calls, pypdf.calls) == (1, 0)
    assert result.state is JobState.QUARANTINED  # not retryable: the file is not re-run
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.retryable) == ("parse_timeout", False)


async def test_the_final_failure_of_a_later_extractor_is_the_one_reported() -> None:
    crash = IngestionError(FailureReason.EXTRACTION_FAILED, "parser_crashed")
    locked = IngestionError(FailureReason.ENCRYPTED, "pdf_user_password")
    docling = _Stub(PDF_MEDIA_TYPE, crash, "docling")
    pypdf = _Stub(PDF_MEDIA_TYPE, locked, "pypdf")
    pdfium = _Stub(PDF_MEDIA_TYPE, _doc(PDF_MEDIA_TYPE, Block(BlockKind.PARAGRAPH, LONG)), "pdfium")
    deps = _deps(b"%PDF-1.7 body", ExtractorRegistry((docling, pypdf, pdfium)))
    result = await _run(deps, "doc.pdf")
    assert pdfium.calls == 0
    assert result.failure is not None
    assert result.failure.reason is FailureReason.ENCRYPTED


async def test_a_typed_failure_is_preferred_over_a_crash_when_nothing_is_final() -> None:
    crash = IngestionError(FailureReason.EXTRACTION_FAILED, "parser_crashed")
    broken = IngestionError(FailureReason.CORRUPT, "pdf_parse_error")
    stubs = (_Stub(PDF_MEDIA_TYPE, crash, "docling"), _Stub(PDF_MEDIA_TYPE, broken, "pypdf"))
    deps = _deps(b"%PDF-1.7 body", ExtractorRegistry(stubs))
    result = await _run(deps, "doc.pdf")
    assert result.failure is not None
    assert result.failure.detail_code == "pdf_parse_error"
