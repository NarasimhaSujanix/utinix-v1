"""A few pages nothing could read do not cost a Knowledge file its other pages (KN-06).

The good pages are indexed and each bad one is marked in the file's Read Quality report. What
must never happen is a gap nobody can see: where there is no report to mark, where more than a
few pages failed, or where the old reading of the file is still searched, the file is refused.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.unit.lens.test_pipeline_profiles import (
    LITE,
    PDF,
    VLM,
    PdfStub,
    _deps,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _job,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _stored,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _text_region,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    paged,
)
from utinix.lens.api import (
    CHAT,
    KNOWLEDGE,
    AttachmentDeps,
    Block,
    BlockKind,
    Concern,
    DocumentMeta,
    ExtractorRegistry,
    FailureReason,
    IngestionDeps,
    IngestionError,
    JobState,
    OcrDeps,
    OcrRegion,
    PageFacts,
    ParsedDocument,
    Problem,
    Profile,
    chunk_document,
    ingest_object,
    read_attachment,
    read_pages,
)
from utinix.lens.fakes import (
    FakeChunkStore,
    FakeEmbedder,
    FakeMask,
    FakeOcr,
    FakePageRenderer,
    FakeReadReports,
)
from utinix.lens.internal.failures import MAX_FAILED_PAGES
from utinix.lens.internal.ladder import SCRIPT_NOT_READ
from utinix.lens.internal.model import as_masked
from utinix.lens.internal.quality import check_text_layer
from utinix.lens.ports import MAX_CONCERNS, ReadReport

JOB = _job(Profile.KNOWLEDGE)
GARBLED = (OcrRegion("text", "\ufffd" * 80, (100, 100, 900, 220)),)


def _unreadable(*bad: int, good: tuple[int, ...] = (), unsure: tuple[int, ...] = ()) -> FakeOcr:
    """Readers that make nothing of the pages in `bad` and read the ones in `good`."""
    answers = {(route, page): GARBLED for page in bad for route in (VLM, LITE)}
    answers |= {(VLM, page): _text_region() for page in good}
    return FakeOcr(answers, unsure=dict.fromkeys(unsure, 0.5))


def _ocr_deps(ocr: FakeOcr, hints: tuple[str, ...] = ()) -> OcrDeps:
    return OcrDeps(ocr=ocr, renderer=FakePageRenderer(), language_hints=hints)


def _file(
    document: ParsedDocument, ocr: FakeOcr, hints: tuple[str, ...] = (), **changes: object
) -> IngestionDeps:
    registry = ExtractorRegistry((PdfStub(document),))
    wiring = {"ocr": _ocr_deps(ocr, hints), "reports": FakeReadReports(), **changes}
    return _deps(PDF, registry, **wiring)


def _report(deps: IngestionDeps, job_id: str = "j1") -> ReadReport:
    assert isinstance(deps.reports, FakeReadReports)
    return deps.reports.saved[job_id]


# ------------------------------------------------------------------------------- the ladder


async def test_the_good_pages_are_kept_and_the_bad_one_is_named() -> None:
    ocr = _unreadable(4, good=(2,))
    result = await read_pages(paged(5, 2, 4), b"pdf", KNOWLEDGE, _ocr_deps(ocr))
    assert result.unread == {4: "ocr_quality"}
    assert result.routes == {2: VLM}  # page 4 has no reading, so no route is claimed for it
    assert [b.page for b in result.document.blocks] == [1, 2, 3, 5]
    check_text_layer(result.document)  # the marked page does not refuse the file a second time


async def test_what_the_bad_page_had_for_a_text_layer_is_not_indexed() -> None:
    """A signature stamp or legacy-font gibberish is why the page went to OCR."""
    document = paged(5, 4)
    stamp = Block(BlockKind.PARAGRAPH, "Digitally signed by the officer", 4)
    document = replace(
        document,
        blocks=(*document.blocks, stamp),
        pages=tuple(PageFacts(4, 31, 1.0) if f.page == 4 else f for f in document.pages),
    )
    result = await read_pages(document, b"pdf", KNOWLEDGE, _ocr_deps(_unreadable(4)))
    assert set(result.unread) == {4}
    assert all(b.page != 4 for b in result.document.blocks)
    assert result.document.pages[3].text_chars == 0


@pytest.mark.parametrize(("pages", "bad", "kept"), [(5, 1, True), (10, 2, True), (9, 2, False)])
async def test_only_a_few_pages_may_be_missing(pages: int, bad: int, kept: bool) -> None:
    missing = tuple(range(2, 2 + bad))
    read = read_pages(paged(pages, *missing), b"pdf", KNOWLEDGE, _ocr_deps(_unreadable(*missing)))
    if kept:
        assert tuple((await read).unread) == missing
        return
    with pytest.raises(IngestionError) as caught:
        await read
    assert caught.value.reason is FailureReason.LOW_QUALITY
    assert caught.value.as_record().pages == missing


async def test_more_pages_than_a_report_can_name_refuse_the_file() -> None:
    bad = tuple(range(1, MAX_FAILED_PAGES + 2))
    document = paged(10 * MAX_FAILED_PAGES, *bad)
    with pytest.raises(IngestionError) as caught:
        await read_pages(document, b"pdf", KNOWLEDGE, _ocr_deps(_unreadable(*bad)))
    assert caught.value.detail_code == "ocr_quality"


async def test_a_file_whose_only_written_page_failed_is_refused_as_unreadable() -> None:
    """Nine blank sheets are no reason to keep it, and "empty" would be the wrong reason."""
    document = paged(10, *range(1, 11))
    with pytest.raises(IngestionError) as caught:
        await read_pages(document, b"pdf", KNOWLEDGE, _ocr_deps(_unreadable(3)))
    assert (caught.value.reason, caught.value.as_record().pages) == (
        FailureReason.LOW_QUALITY,
        (3,),
    )


async def test_a_page_that_may_be_in_an_unreadable_script_is_marked_as_that() -> None:
    ocr = FakeOcr({})  # both readers find nothing, in a deployment for Santali
    result = await read_pages(paged(5, 4), b"pdf", KNOWLEDGE, _ocr_deps(ocr, ("sat", "en")))
    assert result.unread == {4: SCRIPT_NOT_READ}


async def test_numbers_two_readers_disagree_on_are_not_a_page_to_leave_out() -> None:
    """Such a page was read: it is held for an owner, or refused. It never goes missing."""
    rows = "".join(f"<tr><td>{n}</td><td>{n * 7}</td></tr>" for n in range(10, 16))
    lines = tuple(
        OcrRegion("line", f"{n} {n * 9}", (100, 300 + 30 * n, 900, 325 + 30 * n), 0.98)
        for n in range(10, 16)
    )
    table = (OcrRegion("table", f"<table>{rows}</table>", (100, 300, 900, 900)),)
    ocr = FakeOcr({(VLM, 4): table, (LITE, 4): lines})
    settings = replace(KNOWLEDGE, hold_on_digit_mismatch=False)
    with pytest.raises(IngestionError) as caught:
        await read_pages(paged(10, 4), b"pdf", settings, _ocr_deps(ocr))
    assert caught.value.detail_code == "digit_mismatch"


# ----------------------------------------------------------------------------- the settings


def test_only_knowledge_keeps_a_file_with_a_page_missing() -> None:
    """A chat has no report to mark the page in."""
    assert (CHAT.max_unread_share, KNOWLEDGE.max_unread_share) == (0.0, 0.2)


@pytest.mark.parametrize("share", [-0.1, 1.0, float("nan")])
def test_a_share_that_would_keep_a_file_nobody_could_read_is_refused(share: float) -> None:
    with pytest.raises(ValueError, match="profile settings"):
        replace(KNOWLEDGE, max_unread_share=share)


async def test_a_chat_still_refuses_the_file() -> None:
    deps = AttachmentDeps(
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        registry=ExtractorRegistry((PdfStub(paged(5, 4)),)),
        ocr=_ocr_deps(_unreadable(4)),
    )
    for settings in (CHAT, replace(CHAT, max_unread_share=0.2)):
        with pytest.raises(IngestionError) as caught:
            await read_attachment(replace(deps, settings=settings), PDF, filename="a.pdf")
        assert caught.value.as_record().pages == (4,)


# ----------------------------------------------------------------------------- the pipeline


async def test_the_file_is_searchable_and_its_report_marks_the_page() -> None:
    deps = _file(paged(5, 4), _unreadable(4))
    result = await ingest_object(deps, JOB)
    assert (result.state, result.failure) == (JobState.SUCCEEDED, None)
    stored = " ".join(_stored(deps))
    assert "Page 3." in stored
    assert "Page 5." in stored
    report = _report(deps)
    assert report.concerns == (Concern(4, Problem.NOT_READ),)
    assert (report.parts, report.clean, report.quality) == (5, 4, 80)


async def test_an_unreadable_script_is_marked_as_such_and_only_once() -> None:
    deps = _file(paged(5, 4), FakeOcr({}), ("sat", "en"))
    assert (await ingest_object(deps, JOB)).state is JobState.SUCCEEDED
    assert _report(deps).concerns == (Concern(4, Problem.SCRIPT_NOT_READ),)


async def test_without_a_report_to_mark_it_in_the_file_is_refused() -> None:
    deps = _file(paged(5, 4), _unreadable(4), reports=None)
    result = await ingest_object(deps, JOB)
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.pages) == ("ocr_quality", (4,))
    assert _stored(deps) == []


class _ReportsDown(FakeReadReports):
    async def save(self, job_id: str, report: ReadReport) -> None:
        del job_id, report
        raise ConnectionError


async def test_the_file_is_not_published_before_its_mark_is_saved() -> None:
    deps = _file(paged(5, 4), _unreadable(4), reports=_ReportsDown())
    result = await ingest_object(deps, JOB)
    assert result.state is JobState.FAILED
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.retryable) == ("read_report", True)
    assert _stored(deps) == []


async def test_a_file_with_every_page_read_is_published_though_its_report_is_lost() -> None:
    deps = _file(paged(5, 4), _unreadable(good=(4,)), reports=_ReportsDown())
    assert (await ingest_object(deps, JOB)).state is JobState.SUCCEEDED


async def test_a_reread_with_a_page_missing_leaves_the_passages_people_search() -> None:
    chunks = FakeChunkStore()
    await ingest_object(_file(paged(5, 4), _unreadable(good=(4,)), chunks=chunks), JOB)
    before = list(chunks.writes)
    again = replace(JOB, job_id="j2", replaces_version="v1")
    deps = _file(paged(5, 4), _unreadable(4), chunks=chunks)
    result = await ingest_object(deps, again)
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.pages) == ("ocr_quality", (4,))
    assert chunks.writes == before
    assert _report(deps, "j2").concerns == (Concern(4, Problem.NOT_READ),)


async def test_a_new_file_with_a_page_missing_does_not_replace_the_one_people_search() -> None:
    chunks = FakeChunkStore()
    whole = _file(paged(5, 4), _unreadable(good=(4,)), chunks=chunks)
    assert (await ingest_object(whole, JOB)).state is JobState.SUCCEEDED
    before = list(chunks.writes)
    deps = _file(paged(5, 4), _unreadable(4), chunks=chunks)
    result = await ingest_object(deps, replace(JOB, job_id="j2"))
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.pages) == ("ocr_quality", (4,))
    assert chunks.writes == before
    # A document of its own is published: there is no version to lose.
    other = replace(JOB, job_id="j3", doc_family_id="another")
    assert (await ingest_object(deps, other)).state is JobState.SUCCEEDED


async def test_blank_sheets_are_no_share_of_the_pages_that_may_be_missing() -> None:
    """A duplex scan: 6 blank backs and 4 written pages, 2 of which nobody could read."""
    ocr = _unreadable(2, 3, good=(1, 4))
    with pytest.raises(IngestionError) as caught:
        await read_pages(paged(10, *range(1, 11)), b"pdf", KNOWLEDGE, _ocr_deps(ocr))
    assert caught.value.as_record().pages == (2, 3)


async def test_a_file_with_too_little_left_names_the_page_nobody_read() -> None:
    document = paged(5, 4)
    short = tuple(replace(b, text="Page") for b in document.blocks)
    document = replace(
        document,
        blocks=short,
        pages=tuple(replace(f, text_chars=0 if f.page == 4 else 40) for f in document.pages),
    )
    result = await ingest_object(_file(document, _unreadable(4)), JOB)
    assert result.failure is not None
    assert (result.failure.reason, result.failure.pages) == (FailureReason.LOW_QUALITY, (4,))


async def test_a_page_nobody_read_is_named_however_long_the_list_of_doubts_is() -> None:
    pages = MAX_CONCERNS + 20
    guessed = tuple(range(1, pages))
    ocr = _unreadable(pages, good=guessed, unsure=guessed)
    deps = _file(paged(pages, *range(1, pages + 1)), ocr)
    assert (await ingest_object(deps, JOB)).state is JobState.SUCCEEDED
    concerns = _report(deps).concerns
    assert len(concerns) == MAX_CONCERNS
    assert concerns[-1] == Concern(pages, Problem.NOT_READ)
    assert list(concerns) == sorted(concerns, key=lambda c: c.page or 0)


# --------------------------------------------------------------------------------- passages


def _clause(*pages: int) -> tuple[Block, ...]:
    return tuple(
        Block(BlockKind.PARAGRAPH, f"Words of the clause on sheet {n}.", n, ("3",)) for n in pages
    )


def test_no_passage_runs_over_a_page_that_is_missing() -> None:
    """Joined, the end of page 4 and the start of page 6 would read as one sentence."""
    document = as_masked(
        meta=DocumentMeta("", "application/pdf"), blocks=_clause(3, 4, 6), redaction_count=0
    )
    chunks = chunk_document(document, join_pages=True, unread=frozenset({5}))
    assert [c.page for c in chunks] == [3, 6]
    assert "sheet 4" in chunks[0].text
    # A blank back side is not missing: nothing was on it.
    assert len(chunk_document(document, join_pages=True)) == 1


def test_text_after_a_missing_page_is_not_cited_under_the_clause_before_it() -> None:
    next_clause = Block(BlockKind.PARAGRAPH, "9. Disputes go to the forum.", 8, ("9",))
    document = as_masked(
        meta=DocumentMeta("", ""), blocks=(*_clause(3, 5, 7), next_clause), redaction_count=0
    )
    chunks = chunk_document(document, join_pages=True, unread=frozenset({4, 6}))
    assert [(c.page, c.breadcrumb) for c in chunks] == [(3, ("3",)), (5, ()), (7, ()), (8, ("9",))]


def test_a_part_named_before_a_missing_page_is_not_named_after_it() -> None:
    """Annexure C may start on the missing page 4."""
    part = "Annexure B - Tariff"
    named = Block(BlockKind.HEADING, "Annexure D - Forms", 8, ("Annexure D - Forms",))
    blocks = (
        Block(BlockKind.PARAGRAPH, "1. Rates are in rupees.", 3, (part, "1. Rates")),
        Block(BlockKind.PARAGRAPH, "They are for each unit.", 5, (part, "1. Rates")),
        Block(BlockKind.HEADING, "2. Rebate", 5, (part, "2. Rebate")),
        Block(BlockKind.PARAGRAPH, "It is five percent.", 5, (part, "2. Rebate")),
        Block(BlockKind.PARAGRAPH, "3. It is paid monthly.", 6, (part, "3. Payment")),
        named,
        Block(BlockKind.PARAGRAPH, "1. Use form A.", 8, (*named.path, "1. Use")),
    )
    document = as_masked(meta=DocumentMeta("", ""), blocks=blocks, redaction_count=0)
    chunks = chunk_document(document, join_pages=True, unread=frozenset({4}))
    assert [(c.page, c.breadcrumb) for c in chunks] == [
        (3, (part, "1. Rates")),
        (5, ()),
        (5, ("2. Rebate",)),
        (6, ("3. Payment",)),
        (8, (*named.path, "1. Use")),
    ]


@pytest.mark.parametrize("after", ["body", "heading", "nothing"])
def test_a_heading_is_not_carried_over_a_page_that_is_missing(after: str) -> None:
    """The page between may hold another heading, and the text after it may belong to that."""
    parent = Block(BlockKind.HEADING, "3. Security deposit", 4, ("3",))
    child = Block(BlockKind.HEADING, "3.1 Refund", 6, ("3", "3.1"))
    body = Block(BlockKind.PARAGRAPH, "It is refunded on closure.", 6, ("3", "3.1"))
    before = Block(BlockKind.PARAGRAPH, "Loose text.", 4, ("3",))
    blocks = {
        "body": (parent, replace(body, path=("3",))),
        "heading": (parent, child, body),
        "nothing": (before, replace(parent, page=6)),
    }[after]
    document = as_masked(meta=DocumentMeta("", ""), blocks=blocks, redaction_count=0)
    assert len(chunk_document(document, join_pages=True)) == 1
    apart = chunk_document(document, join_pages=True, unread=frozenset({5}))
    assert [c.page for c in apart] == [4, 6]


async def test_the_pipeline_tells_the_chunker_which_pages_are_missing() -> None:
    document = ParsedDocument(
        DocumentMeta("", "application/pdf", page_count=5),
        tuple(replace(b, text=f"{b.text} {'It applies. ' * 5}") for b in _clause(1, 2, 3, 5)),
        tuple(PageFacts(n, 0 if n == 4 else 95, 1.0 if n == 4 else 0.0) for n in range(1, 6)),
    )
    deps = _file(document, _unreadable(4))
    assert (await ingest_object(deps, JOB)).state is JobState.SUCCEEDED
    assert not [text for text in _stored(deps) if "sheet 3" in text and "sheet 5" in text]
    assert [text for text in _stored(deps) if "sheet 2" in text and "sheet 3" in text]
