"""One pipeline, two profiles: the gate, the limits, the deadline, OCR and chunking per lane."""

from __future__ import annotations

import asyncio
import struct
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import date

import pytest

from utinix.lens.api import (
    CHAT,
    KNOWLEDGE,
    PIPELINE_VERSION,
    Block,
    BlockKind,
    DocumentMeta,
    Embedding,
    ExtractorRegistry,
    FailureReason,
    IngestionDeps,
    IngestionJob,
    JobState,
    OcrDeps,
    OcrPage,
    OcrRegion,
    OcrUnavailable,
    PageFacts,
    PageImage,
    PageRoute,
    ParsedDocument,
    Profile,
    ProfileSettings,
    chunk_document,
    default_registry,
    default_settings,
    idempotency_key,
    ingest_object,
)
from utinix.lens.fakes import (
    REDACTION,
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeHeldStore,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
    FakeOcr,
    FakePageRenderer,
)
from utinix.lens.internal import pipeline
from utinix.lens.internal.chunks import Chunk
from utinix.lens.internal.model import MaskedDocument, as_masked
from utinix.lens.internal.profiles import CHAT_MAX_BYTES, CHAT_MAX_PAGES

from .office_builder import minimal_docx

OBJECT_REF = "o1"
PDF = b"%PDF-1.7 placeholder"
LITE, VLM = PageRoute.OCR_LITE, PageRoute.OCR_VLM
TEXT = "The licensee shall publish the tariff schedule on its website every year. " * 4
SCAN = "The security deposit is refundable. Consumer Aadhaar 1234 5678 9012 is on record here."


class PdfStub:
    """A PDF parser stub: returns a fixed document and counts its calls."""

    def __init__(self, document: ParsedDocument, name: str = "pdfium") -> None:
        self._document, self._name, self.calls = document, name, 0

    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({"application/pdf"})

    @property
    def parser_name(self) -> str:
        return self._name

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        del payload
        self.calls += 1
        return replace(
            self._document, meta=replace(meta, page_count=self._document.meta.page_count)
        )


def paged(pages: int, *scanned: int) -> ParsedDocument:
    blocks = tuple(
        Block(BlockKind.PARAGRAPH, f"Page {n}. {TEXT}", n)
        for n in range(1, pages + 1)
        if n not in scanned
    )
    facts = tuple(
        PageFacts(n, 0, 1.0) if n in scanned else PageFacts(n, len(TEXT), 0.0)
        for n in range(1, pages + 1)
    )
    return ParsedDocument(DocumentMeta("", "application/pdf", page_count=pages), blocks, facts)


def png(width: int = 800, height: int = 600) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    crc = struct.pack(">I", zlib.crc32(b"IHDR" + header) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + header + crc


def _deps(
    payload: bytes, registry: ExtractorRegistry | None = None, **changes: object
) -> IngestionDeps:
    deps = IngestionDeps(
        objects=FakeObjectStore({OBJECT_REF: payload}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=registry if registry is not None else default_registry(),
        today=lambda: date(2026, 7, 1),
    )
    return replace(deps, **changes)


def _job(profile: Profile, filename: str | None = "doc.pdf", **changes: object) -> IngestionJob:
    job = IngestionJob(
        job_id="j1",
        collection_id="c1",
        object_ref=OBJECT_REF,
        doc_family_id="fam1",
        filename=filename,
        profile=profile,
    )
    return replace(job, **changes)


def _stored(deps: IngestionDeps) -> list[str]:
    assert isinstance(deps.chunks, FakeChunkStore)
    return [chunk.text for chunk in deps.chunks.stored_chunks()]


def _ocr(answers: Mapping[tuple[PageRoute, int], Sequence[OcrRegion] | Exception]) -> OcrDeps:
    return OcrDeps(ocr=FakeOcr(answers), renderer=FakePageRenderer())


def _always(settings: ProfileSettings) -> Callable[[Profile], ProfileSettings]:
    def choose(profile: Profile) -> ProfileSettings:
        del profile
        return settings

    return choose


def _text_region(content: str = SCAN) -> tuple[OcrRegion, ...]:
    return (OcrRegion("text", content, (100, 100, 900, 220)),)


# ------------------------------------------------------------------------------ the settings


def test_chat_accepts_up_to_25_mib_and_knowledge_has_no_limit() -> None:
    assert CHAT.intake.max_bytes == CHAT_MAX_BYTES == 25 * 1024 * 1024
    assert CHAT.intake.max_pages == CHAT_MAX_PAGES == 50
    assert KNOWLEDGE.intake.max_bytes is None
    assert KNOWLEDGE.intake.max_pages is None
    assert KNOWLEDGE.max_ocr_pages is None
    assert KNOWLEDGE.max_chunks is None


def test_the_bomb_guards_stay_on_in_both_lanes() -> None:
    for settings in (CHAT, KNOWLEDGE):
        assert settings.intake.max_unpacked_bytes > 0
        assert settings.intake.max_compression_ratio > 0
        assert settings.intake.max_image_pixels > 0
        assert settings.intake.refuse_active_content


def test_the_lanes_differ_only_where_the_plan_says() -> None:
    assert default_settings(Profile.CHAT) is CHAT
    assert default_settings(Profile.KNOWLEDGE) is KNOWLEDGE
    assert (CHAT.deadline_seconds, CHAT.deadline_is_terminal) == (60.0, True)
    assert (KNOWLEDGE.deadline_seconds, KNOWLEDGE.deadline_is_terminal) == (900.0, False)
    assert CHAT.ocr_ladder == (LITE, VLM)
    assert KNOWLEDGE.ocr_ladder == (VLM, LITE)
    assert "docling" in CHAT.excluded_parsers
    assert not KNOWLEDGE.excluded_parsers
    assert (CHAT.join_pages, KNOWLEDGE.join_pages) == (False, True)
    assert (CHAT.cross_check_digits, KNOWLEDGE.cross_check_digits) == (False, True)
    assert (CHAT.hold_on_digit_mismatch, KNOWLEDGE.hold_on_digit_mismatch) == (False, True)
    assert CHAT.intake.allowed_media_types < KNOWLEDGE.intake.allowed_media_types
    assert IngestionJob("j", "c", "o").profile is Profile.KNOWLEDGE


@pytest.mark.parametrize(
    "bad",
    [
        {"deadline_seconds": 0.0},
        {"deadline_seconds": float("inf")},
        {"ocr_ladder": (PageRoute.NATIVE,)},
        {"ocr_ladder": (LITE, LITE)},
        {"max_ocr_pages": 0},
        {"max_chunks": 0},
        {"ocr_seconds_per_page": -1.0},
        {"ocr_seconds_per_page": float("inf")},
    ],
)
def test_settings_that_would_disable_a_bound_are_refused(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="profile settings"):
        replace(CHAT, **bad)


def test_the_idempotency_key_is_the_bytes_the_lane_and_the_pipeline() -> None:
    sha = "ab" * 32
    key = idempotency_key(sha, Profile.CHAT)
    assert key == f"{sha}:chat:{PIPELINE_VERSION}"
    assert key != idempotency_key(sha, Profile.KNOWLEDGE)
    assert key != idempotency_key(sha, Profile.CHAT, "lens-9.9.9")
    with pytest.raises(ValueError, match="sha256"):
        idempotency_key("not-a-hash", Profile.CHAT)


# ------------------------------------------------------------------------------ the gate


def _small(settings: ProfileSettings, max_bytes: int | None) -> ProfileSettings:
    return replace(settings, intake=replace(settings.intake, max_bytes=max_bytes))


async def test_chat_refuses_a_file_over_its_size_limit_and_knowledge_takes_it() -> None:
    payload = b"Tariff schedule for domestic consumers of the licensee. " * 40
    lanes = {Profile.CHAT: _small(CHAT, 1000), Profile.KNOWLEDGE: KNOWLEDGE}
    chat = await ingest_object(
        _deps(payload, profiles=lanes.__getitem__), _job(Profile.CHAT, "note.txt")
    )
    assert chat.state is JobState.QUARANTINED
    assert chat.failure is not None
    assert chat.failure.reason is FailureReason.TOO_LARGE
    assert chat.failure.detail_code == "byte_cap_exceeded"
    knowledge = await ingest_object(
        _deps(payload, profiles=lanes.__getitem__), _job(Profile.KNOWLEDGE, "note.txt")
    )
    assert knowledge.state is JobState.SUCCEEDED


async def test_chat_needs_a_filename_and_knowledge_does_not() -> None:
    payload = b"Tariff schedule for domestic consumers of the licensee, effective this year."
    chat = await ingest_object(_deps(payload), _job(Profile.CHAT, None))
    assert chat.failure is not None
    assert (chat.failure.reason, chat.failure.detail_code) == (
        FailureReason.TYPE_NOT_ALLOWED,
        "filename_missing",
    )
    knowledge = await ingest_object(_deps(payload), _job(Profile.KNOWLEDGE, None))
    assert knowledge.state is JobState.SUCCEEDED


@pytest.mark.parametrize(
    ("payload", "filename", "declared", "reason", "detail"),
    [
        (
            b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64,
            "invoice.pdf",
            None,
            "type_not_allowed",
            "executable",
        ),
        (PDF, "report.txt", None, "type_mismatch", "extension_mismatch"),
        (PDF, "report.pdf", "image/png", "type_mismatch", "declared_type_mismatch"),
        (PDF, "report.pdf.exe", None, "type_not_allowed", "extension_not_allowed"),
        (PDF, "shell.php.pdf", None, "type_not_allowed", "filename_double_extension"),
        (PDF, "report.pdf%00.txt", None, "type_not_allowed", "filename_control_character"),
        (PDF, "..%2f..%2fetc%2fpasswd", None, "type_not_allowed", "filename_path_separator"),
        (
            b"PK\x03\x04" + b"\x00" * 40,
            "bundle.zip",
            None,
            "type_not_allowed",
            "extension_not_allowed",
        ),
        (
            PDF + b" /JavaScript (app.alert(1))",
            "form.pdf",
            None,
            "macros_present",
            "pdf_javascript",
        ),
        (b"", "empty.pdf", None, "empty_document", "empty_file"),
    ],
)
async def test_the_gate_refuses_before_any_parser_runs(
    payload: bytes, filename: str, declared: str | None, reason: str, detail: str
) -> None:
    parser = PdfStub(paged(1))
    deps = _deps(payload, ExtractorRegistry((parser,)))
    result = await ingest_object(deps, _job(Profile.CHAT, filename, declared_media_type=declared))
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.reason.value, result.failure.detail_code) == (reason, detail)
    assert result.failure.retryable is False
    assert parser.calls == 0
    assert _stored(deps) == []


async def test_a_macro_enabled_word_file_is_refused_unparsed() -> None:
    import io  # noqa: PLC0415 - only this test builds a package by hand
    import zipfile  # noqa: PLC0415

    source = zipfile.ZipFile(io.BytesIO(minimal_docx([("", "Security deposit is refundable.")])))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for name in source.namelist():
            target.writestr(name, source.read(name))
        target.writestr("word/vbaProject.bin", b"\xd0\xcf\x11\xe0macro")
    result = await ingest_object(_deps(buffer.getvalue()), _job(Profile.KNOWLEDGE, "order.docx"))
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code) == (
        FailureReason.MACROS_PRESENT,
        "vba_project",
    )


async def test_chat_refuses_more_pages_than_it_reads() -> None:
    parser = PdfStub(paged(CHAT_MAX_PAGES + 1))
    result = await ingest_object(_deps(PDF, ExtractorRegistry((parser,))), _job(Profile.CHAT))
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code) == (
        FailureReason.TOO_MANY_PAGES,
        "page_cap_exceeded",
    )
    knowledge = await ingest_object(
        _deps(PDF, ExtractorRegistry((PdfStub(paged(CHAT_MAX_PAGES + 1)),))),
        _job(Profile.KNOWLEDGE),
    )
    assert knowledge.state is JobState.SUCCEEDED


# -------------------------------------------------------------------------------- routing


async def test_chat_skips_the_slow_layout_parser_and_knowledge_uses_it() -> None:
    docling, pdfium = PdfStub(paged(1), "docling"), PdfStub(paged(1), "pdfium")
    registry = ExtractorRegistry((docling, pdfium))
    await ingest_object(_deps(PDF, registry), _job(Profile.CHAT))
    assert (docling.calls, pdfium.calls) == (0, 1)
    await ingest_object(_deps(PDF, registry), _job(Profile.KNOWLEDGE))
    assert (docling.calls, pdfium.calls) == (1, 1)


async def test_a_lane_with_no_parser_left_is_unsupported() -> None:
    registry = ExtractorRegistry((PdfStub(paged(1), "docling"),))
    result = await ingest_object(_deps(PDF, registry), _job(Profile.CHAT))
    assert result.failure is not None
    assert result.failure.reason is FailureReason.UNSUPPORTED_TYPE


async def test_every_document_is_stamped_with_the_pipeline_and_its_readers() -> None:
    deps = _deps(
        PDF, ExtractorRegistry((PdfStub(paged(2, 2)),)), ocr=_ocr({(VLM, 2): _text_region()})
    )
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.SUCCEEDED
    assert isinstance(deps.chunks, FakeChunkStore)
    meta = deps.chunks.writes[0].meta
    assert meta.pipeline_version == PIPELINE_VERSION
    assert meta.extractors == ("pdfium", "fake-ocr_vlm")


# ------------------------------------------------------------------------------------- OCR


async def test_a_part_scanned_pdf_keeps_its_text_pages_and_gains_its_scanned_ones() -> None:
    deps = _deps(
        PDF, ExtractorRegistry((PdfStub(paged(3, 2)),)), ocr=_ocr({(VLM, 2): _text_region()})
    )
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.SUCCEEDED
    stored = " ".join(_stored(deps))
    assert "Page 1." in stored
    assert "Page 3." in stored
    assert "security deposit is refundable" in stored


async def test_text_read_by_ocr_is_masked_like_any_other_text() -> None:
    deps = _deps(
        PDF, ExtractorRegistry((PdfStub(paged(1, 1)),)), ocr=_ocr({(VLM, 1): _text_region()})
    )
    await ingest_object(deps, _job(Profile.KNOWLEDGE))
    stored = " ".join(_stored(deps))
    assert "1234 5678 9012" not in stored
    assert REDACTION in stored


async def test_a_fully_scanned_pdf_is_still_refused_when_no_ocr_is_deployed() -> None:
    result = await ingest_object(
        _deps(PDF, ExtractorRegistry((PdfStub(paged(2, 1, 2)),))), _job(Profile.KNOWLEDGE)
    )
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert result.failure.detail_code == "no_text_layer"


async def test_an_ocr_outage_is_retried_not_quarantined() -> None:
    deps = _deps(
        PDF,
        ExtractorRegistry((PdfStub(paged(1, 1)),)),
        ocr=_ocr({(VLM, 1): OcrUnavailable("down")}),
    )
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.FAILED
    assert result.failure is not None
    assert result.failure.reason is FailureReason.DEPENDENCY_UNAVAILABLE
    assert (result.failure.detail_code, result.failure.retryable) == ("ocr", True)


async def test_a_page_ocr_cannot_read_quarantines_the_document_with_the_page_number() -> None:
    noise = "\n".join(["The licensee shall refund the deposit."] * 9)
    deps = _deps(
        PDF,
        ExtractorRegistry((PdfStub(paged(3, 3)),)),
        ocr=_ocr({(VLM, 3): _text_region(noise), (LITE, 3): _text_region(noise)}),
    )
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert result.failure.reason is FailureReason.LOW_QUALITY
    assert result.failure.pages == (3,)
    assert _stored(deps) == []
    assert isinstance(deps.audit, FakeAudit)
    assert deps.audit.events[-1].failure == result.failure


TABLE = (
    "<table><tr><td>Slab</td><td>Rate</td><td>Fixed</td></tr>"
    "<tr><td>0-50</td><td>1.95</td><td>40</td></tr>"
    "<tr><td>51-100</td><td>3.70</td><td>60</td></tr>"
    "<tr><td>101-200</td><td>4.80</td><td>85</td></tr></table>"
)
"""A tariff table as the vision model read it: 3.70 where the page says 3.10."""
TABLE_LINES = (
    OcrRegion("line", "Slab Rate Fixed", (120, 320, 880, 350), 0.98),
    OcrRegion("line", "0-50 1.95 40", (120, 360, 880, 390), 0.98),
    OcrRegion("line", "51-100 3.10 60", (120, 400, 880, 430), 0.98),
    OcrRegion("line", "101-200 4.80 85", (120, 440, 880, 470), 0.98),
)


def _mismatch_on_page_3(**changes: object) -> IngestionDeps:
    """A three-page PDF whose scanned page 3 is a table the two readers disagree on."""
    table = (OcrRegion("table", TABLE, (100, 300, 900, 500)),)
    return _deps(
        PDF,
        ExtractorRegistry((PdfStub(paged(3, 3)),)),
        ocr=_ocr({(VLM, 3): table, (LITE, 3): TABLE_LINES}),
        **changes,
    )


async def test_a_digit_mismatch_is_held_for_an_owner_and_kept_out_of_search() -> None:
    held_store = FakeHeldStore()
    deps = _mismatch_on_page_3(held_store=held_store)
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))

    assert result.state is JobState.HELD
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code) == (
        FailureReason.LOW_QUALITY,
        "digit_mismatch",
    )
    assert (result.failure.pages, result.failure.retryable) == ((3,), False)
    assert _stored(deps) == []  # nothing a search could return

    (held,) = held_store.writes
    assert (held.write.collection_id, held.write.doc_family_id) == ("c1", "fam1")
    assert result.chunk_count == len(held.write.chunks) > 0
    assert any("3.70" in chunk.text for chunk in held.write.chunks)  # read to the end, as read
    (finding,) = held.findings
    assert finding.page == 3
    assert finding.bbox == pytest.approx((0.1, 300 / 1400, 0.9, 500 / 1400))
    assert (finding.missing, finding.extra) == (1, 1)
    assert "3.70" not in repr(finding)  # a place and counts, never a value (I-1)
    assert "3.10" not in repr(finding)

    assert isinstance(deps.audit, FakeAudit)
    event = deps.audit.events[-1]
    assert (event.event, event.failure, event.chunk_count) == (
        "document_held",
        result.failure,
        result.chunk_count,
    )


async def test_without_a_held_store_a_digit_mismatch_is_still_a_refusal() -> None:
    deps = _mismatch_on_page_3()
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.pages) == ("digit_mismatch", (3,))
    assert _stored(deps) == []
    assert isinstance(deps.audit, FakeAudit)
    assert deps.audit.events[-1].event == "document_rejected"


# ------------------------------------------------------- personal data held for review (AD-KN-02)

WITH_AADHAAR = f"{TEXT} The applicant's Aadhaar 1234 5678 9012 is on the form."


def _one_page(text: str) -> IngestionDeps:
    """A one-page PDF with a text layer, so nothing but the masker decides."""
    document = ParsedDocument(
        DocumentMeta("", "application/pdf", page_count=1),
        (Block(BlockKind.PARAGRAPH, text, 1),),
        (PageFacts(1, len(text), 0.0),),
    )
    return _deps(PDF, ExtractorRegistry((PdfStub(document),)))


async def test_a_collection_that_holds_personal_data_holds_a_document_with_any_masked() -> None:
    held_store = FakeHeldStore()
    deps = replace(_one_page(WITH_AADHAAR), held_store=held_store)
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE, hold_personal_data=True))

    assert result.state is JobState.HELD
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code, result.failure.retryable) == (
        FailureReason.PERSONAL_DATA,
        "personal_data_review",
        False,
    )
    assert _stored(deps) == []  # nothing a search could return until an owner accepts it
    (held,) = held_store.writes
    assert (held.personal_data, held.findings) == (True, ())
    text = " ".join(chunk.text for chunk in held.write.chunks)
    assert "1234 5678 9012" not in text  # held documents are masked too (I-6)
    assert REDACTION in text
    assert isinstance(deps.audit, FakeAudit)
    assert deps.audit.events[-1].event == "document_held"
    assert deps.audit.events[-1].redaction_count >= 1


async def test_a_document_with_nothing_masked_is_published_even_when_the_rule_holds() -> None:
    held_store = FakeHeldStore()
    deps = replace(_one_page(TEXT), held_store=held_store)
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE, hold_personal_data=True))
    assert result.state is JobState.SUCCEEDED
    assert held_store.writes == []
    assert _stored(deps)


async def test_the_mask_rule_publishes_a_masked_document_as_before() -> None:
    held_store = FakeHeldStore()
    deps = replace(_one_page(WITH_AADHAAR), held_store=held_store)
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.SUCCEEDED
    assert held_store.writes == []
    stored = " ".join(_stored(deps))
    assert "1234 5678 9012" not in stored
    assert REDACTION in stored


async def test_without_a_held_store_the_hold_rule_refuses_rather_than_publishes() -> None:
    deps = _one_page(WITH_AADHAAR)
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE, hold_personal_data=True))
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code) == (
        FailureReason.PERSONAL_DATA,
        "personal_data_review",
    )
    assert _stored(deps) == []


async def test_a_held_store_refuses_a_hold_with_both_reasons_or_neither() -> None:
    held_store = FakeHeldStore()
    meta = DocumentMeta("", "application/pdf")
    with pytest.raises(ValueError, match="never both"):
        await held_store.write_held(
            collection_id="c1",
            doc_family_id="fam1",
            meta=meta,
            chunks=(),
            content_sha256="0" * 64,
            findings=(),
        )


async def test_a_held_document_an_owner_accepted_is_not_held_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held_store = FakeHeldStore()
    deps = _mismatch_on_page_3(held_store=held_store)
    await ingest_object(deps, _job(Profile.KNOWLEDGE))
    (held,) = held_store.writes
    # The owner accepts: the version becomes the one in force, exactly as written.
    await deps.chunks.write(
        collection_id=held.write.collection_id,
        doc_family_id=held.write.doc_family_id,
        meta=held.write.meta,
        chunks=held.write.chunks,
        content_sha256=held.write.content_sha256,
    )
    again = await ingest_object(deps, _job(Profile.KNOWLEDGE, job_id="j2"))
    assert again.state is JobState.SUCCEEDED
    assert len(held_store.writes) == 1

    # Cut better, the same accepted numbers are refreshed in place: still nothing to decide.
    page = as_masked(meta=held.write.meta, blocks=paged(1).blocks, redaction_count=0)
    better = chunk_document(page)

    def recut_document(
        document: MaskedDocument, *, join_pages: bool, unread: frozenset[int]
    ) -> tuple[Chunk, ...]:
        del document, join_pages, unread
        return better

    monkeypatch.setattr(pipeline, "chunk_document", recut_document)
    recut = await ingest_object(deps, _job(Profile.KNOWLEDGE, job_id="j3"))
    assert recut.state is JobState.SUCCEEDED
    assert len(held_store.writes) == 1
    assert _stored(deps) == [chunk.text for chunk in better]


async def test_a_job_another_worker_took_over_holds_nothing() -> None:
    held_store, jobs = FakeHeldStore(), FakeJobStore()
    jobs.lost.add("j1")
    deps = _mismatch_on_page_3(held_store=held_store, jobs=jobs)
    await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert held_store.writes == []
    assert _stored(deps) == []


async def test_a_photo_is_read_by_ocr() -> None:
    lines = (OcrRegion("line", SCAN, (50, 50, 750, 90), 0.96),)
    deps = _deps(png(), ocr=OcrDeps(ocr=FakeOcr({(LITE, 1): lines})))
    result = await ingest_object(deps, _job(Profile.CHAT, "bill.png"))
    assert result.state is JobState.SUCCEEDED
    assert "security deposit is refundable" in " ".join(_stored(deps))
    assert isinstance(deps.chunks, FakeChunkStore)
    assert deps.chunks.writes[0].meta.extractors == ("image", "fake-ocr_lite")


async def test_a_photo_without_ocr_is_refused_as_needing_it() -> None:
    result = await ingest_object(_deps(png()), _job(Profile.CHAT, "bill.png"))
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code) == (
        FailureReason.EXTRACTION_FAILED,
        "needs_ocr",
    )


async def test_an_image_bomb_is_refused_from_its_header() -> None:
    result = await ingest_object(_deps(png(60_000, 60_000)), _job(Profile.CHAT, "huge.png"))
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code) == (
        FailureReason.TOO_LARGE,
        "image_pixel_cap",
    )


# -------------------------------------------------------------------------------- deadline


class _Stuck:
    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        del texts
        await asyncio.Event().wait()
        return ()


@pytest.mark.parametrize(
    ("profile", "state", "reason", "retryable"),
    [
        (Profile.CHAT, JobState.QUARANTINED, FailureReason.TIMEOUT, False),
        (Profile.KNOWLEDGE, JobState.FAILED, FailureReason.DEPENDENCY_UNAVAILABLE, True),
    ],
)
async def test_running_out_of_time_means_different_things_in_each_lane(
    profile: Profile, state: JobState, reason: FailureReason, retryable: bool
) -> None:
    payload = b"Tariff schedule for domestic consumers of the licensee, effective this year."
    deps = _deps(payload, embedder=_Stuck(), job_deadline_seconds=0.05)
    result = await ingest_object(deps, _job(profile, "note.txt"))
    assert result.state is state
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code) == (reason, "job_deadline")
    assert result.failure.retryable is retryable


async def test_a_lanes_own_deadline_applies_when_it_is_the_shorter() -> None:
    payload = b"Tariff schedule for domestic consumers of the licensee, effective this year."
    quick = replace(CHAT, deadline_seconds=0.05)
    deps = _deps(payload, embedder=_Stuck(), profiles=_always(quick))
    result = await ingest_object(deps, _job(Profile.CHAT, "note.txt"))
    assert result.failure is not None
    assert result.failure.reason is FailureReason.TIMEOUT


class _SlowOcr(FakeOcr):
    async def read_page(
        self, image: PageImage, *, route: PageRoute, language_hints: Sequence[str]
    ) -> OcrPage:
        await asyncio.sleep(0.2)
        return await super().read_page(image, route=route, language_hints=language_hints)


@pytest.mark.parametrize(
    ("allowance", "state"), [(0.0, JobState.FAILED), (30.0, JobState.SUCCEEDED)]
)
async def test_each_page_ocr_reads_buys_the_job_more_time(
    allowance: float, state: JobState
) -> None:
    settings = replace(KNOWLEDGE, ocr_seconds_per_page=allowance, cross_check_digits=False)
    ocr = _SlowOcr({(VLM, 1): _text_region()})
    deps = _deps(
        PDF,
        ExtractorRegistry([PdfStub(paged(1, 1))]),
        ocr=OcrDeps(ocr=ocr, renderer=FakePageRenderer()),
        profiles=_always(settings),
        job_deadline_seconds=0.1,
    )
    assert (await ingest_object(deps, _job(Profile.KNOWLEDGE))).state is state


# -------------------------------------------------------------------------------- chunking


def _clause_across_pages() -> tuple[Block, ...]:
    return (
        Block(BlockKind.HEADING, "3. Security deposit", 4, ("3",)),
        Block(BlockKind.PARAGRAPH, "The deposit is refundable on closure", 4, ("3",)),
        Block(BlockKind.PARAGRAPH, "after all dues are settled in full.", 5, ("3",)),
        Block(BlockKind.TABLE, "Slab: 0-50 | Rate: 1.95", 5, ("3",)),
        Block(BlockKind.TABLE, "Slab: 51-100 | Rate: 3.10", 6, ("3",)),
        Block(BlockKind.PARAGRAPH, "Loose text with no clause.", 6),
        Block(BlockKind.PARAGRAPH, "More loose text, next page.", 7),
    )


def test_knowledge_keeps_a_clause_together_across_a_page_break() -> None:
    document = as_masked(
        meta=DocumentMeta("", "application/pdf"), blocks=_clause_across_pages(), redaction_count=0
    )
    joined = chunk_document(document, join_pages=True)
    assert joined[0].text.endswith("after all dues are settled in full.")
    assert joined[0].page == 4  # cited to the page the clause starts on
    assert [c.page for c in joined[1:]] == [5, 6, 6, 7]  # rows and loose text stay page-bound


def test_chat_chunks_never_cross_a_page() -> None:
    document = as_masked(
        meta=DocumentMeta("", "application/pdf"), blocks=_clause_across_pages(), redaction_count=0
    )
    bounded = chunk_document(document)
    assert [c.page for c in bounded] == [4, 5, 5, 6, 6, 7]
