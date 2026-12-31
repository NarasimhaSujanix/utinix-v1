"""The OCR ladder: per-page routing, one escalation, blank pages, digit cross-check."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Final

import pytest

from utinix.lens.api import (
    CHAT,
    KNOWLEDGE,
    Block,
    BlockKind,
    DocBlock,
    DocumentMeta,
    FailureReason,
    IngestionError,
    OcrDeps,
    OcrPage,
    OcrRegion,
    OcrReplyError,
    OcrUnavailable,
    OcrVerdict,
    PageFacts,
    PageImage,
    PageRoute,
    ParsedDocument,
    TableCheck,
    judge_page,
    read_pages,
)
from utinix.lens.fakes import FakeOcr, FakePageRenderer
from utinix.lens.internal import ladder
from utinix.lens.internal.ladder import MIN_CONTENT_CHARS
from utinix.lens.internal.profiles import ProfileSettings
from utinix.lens.internal.quality import check_text_layer

LITE, VLM = PageRoute.OCR_LITE, PageRoute.OCR_VLM
NATIVE_TEXT = "The licensee shall publish the tariff schedule on its website every year. " * 4
SCAN_TEXT = "The security deposit is refundable on closure of the connection after all dues."
TABLE_HTML = (
    "<table><tr><td>Slab</td><td>Rate</td><td>Fixed</td></tr>"
    "<tr><td>0-50</td><td>1.95</td><td>40</td></tr>"
    "<tr><td>51-100</td><td>3.10</td><td>60</td></tr>"
    "<tr><td>101-200</td><td>4.80</td><td>85</td></tr></table>"
)
PAGE_TEXT = "consumer 4471 owes 9,300"
"""Stands for page text inside an error a hostile reply caused: it must not travel (I-1)."""
HOSTILE = [
    ValueError(PAGE_TEXT),
    OverflowError(PAGE_TEXT),
    RecursionError(PAGE_TEXT),
    OcrReplyError(PAGE_TEXT),
]
"""What parsing or judging a hostile reply can raise."""
OUTAGES = [OcrUnavailable("down"), ConnectionError("reset"), TimeoutError("slow")]
TABLE_LINES = (
    OcrRegion("line", "Slab Rate Fixed", (120, 320, 880, 350), 0.98),
    OcrRegion("line", "0-50 1.95 40", (120, 360, 880, 390), 0.98),
    OcrRegion("line", "51-100 3.10 60", (120, 400, 880, 430), 0.98),
    OcrRegion("line", "101-200 4.80 85", (120, 440, 880, 470), 0.98),
)


def _text(content: str = SCAN_TEXT, confidence: float | None = None) -> tuple[OcrRegion, ...]:
    return (OcrRegion("text", content, (100, 100, 900, 220), confidence),)


def _line(content: str = SCAN_TEXT, confidence: float = 0.97) -> tuple[OcrRegion, ...]:
    return (OcrRegion("line", content, (100, 100, 900, 140), confidence),)


def _document(*scanned: int, pages: int = 3, media_type: str = "application/pdf") -> ParsedDocument:
    """`pages` pages; those in `scanned` are pictures with no text, the rest have a text layer."""
    blocks = tuple(
        Block(BlockKind.PARAGRAPH, f"Page {n}. {NATIVE_TEXT}", n)
        for n in range(1, pages + 1)
        if n not in scanned
    )
    facts = tuple(
        PageFacts(n, 0, 1.0) if n in scanned else PageFacts(n, len(NATIVE_TEXT), 0.0)
        for n in range(1, pages + 1)
    )
    return ParsedDocument(DocumentMeta("", media_type, page_count=pages), blocks, facts)


def _deps(ocr: FakeOcr, language_hints: tuple[str, ...] = ()) -> OcrDeps:
    return OcrDeps(ocr=ocr, renderer=FakePageRenderer(), language_hints=language_hints)


async def test_only_the_pages_without_text_are_read() -> None:
    ocr = FakeOcr({(VLM, 2): _text()})
    result = await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(ocr))
    assert ocr.calls == [(VLM, 2)]
    assert result.routes == {2: VLM}
    assert [b.page for b in result.document.blocks] == [1, 2, 3]
    assert result.document.blocks[1].text == SCAN_TEXT
    assert [f.route for f in result.document.pages] == [PageRoute.NATIVE, VLM, PageRoute.NATIVE]
    assert result.document.pages[1].text_chars == len(SCAN_TEXT)
    assert result.engines == ("fake-ocr_vlm",)
    check_text_layer(result.document)  # the scan no longer refuses the document


async def test_a_document_with_text_on_every_page_is_left_alone() -> None:
    ocr = FakeOcr()
    document = _document()
    result = await read_pages(document, b"pdf", KNOWLEDGE, _deps(ocr))
    assert result.document is document
    assert ocr.calls == []
    assert result.routes == {}


async def test_each_profile_tries_its_own_route_first() -> None:
    answers = {(LITE, 1): _line(), (VLM, 1): _text()}
    chat, knowledge = FakeOcr(answers), FakeOcr(answers)
    await read_pages(_document(1, pages=1), b"pdf", CHAT, _deps(chat))
    await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(knowledge))
    assert chat.calls == [(LITE, 1)]
    assert knowledge.calls == [(VLM, 1)]


async def test_a_failed_page_is_read_once_more_by_the_next_route() -> None:
    ocr = FakeOcr({(LITE, 1): _line(confidence=0.4), (VLM, 1): _text()})
    result = await read_pages(_document(1, pages=1), b"pdf", CHAT, _deps(ocr))
    assert ocr.calls == [(LITE, 1), (VLM, 1)]
    assert result.routes == {1: VLM}
    assert result.escalated == 1


@pytest.mark.parametrize("error", HOSTILE)
async def test_a_reply_that_cannot_be_understood_escalates(error: Exception) -> None:
    # OverflowError: a number in the reply too large to place (int of 1e400) is a bad reply too.
    ocr = FakeOcr({(VLM, 1): error, (LITE, 1): _line()})
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert result.routes == {1: LITE}
    assert result.escalated == 1


async def test_a_page_no_route_reads_well_refuses_the_document_and_names_the_page() -> None:
    ocr = FakeOcr(
        {
            (VLM, 2): _text(),
            (VLM, 3): _text("\n".join(["The licensee shall refund the deposit."] * 9)),
            (LITE, 3): _line(confidence=0.3),
        }
    )
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2, 3), b"pdf", KNOWLEDGE, _deps(ocr))
    assert caught.value.reason is FailureReason.LOW_QUALITY
    assert caught.value.detail_code == "ocr_quality"
    assert caught.value.as_record().pages == (3,)
    assert caught.value.as_record().retryable is False
    assert SCAN_TEXT not in str(caught.value)


async def test_a_page_every_route_reads_as_empty_is_a_blank_page() -> None:
    ocr = FakeOcr({(VLM, 2): _text()})  # page 3 has no scripted answer: both routes read nothing
    result = await read_pages(_document(2, 3), b"pdf", KNOWLEDGE, _deps(ocr))
    assert (VLM, 3) in ocr.calls
    assert (LITE, 3) in ocr.calls
    assert result.empty_pages == 1
    assert result.routes == {2: VLM, 3: VLM}
    assert all(b.page != 3 for b in result.document.blocks)
    check_text_layer(result.document)


async def test_a_blank_page_in_a_deployment_for_an_unreadable_script_is_refused() -> None:
    # Santali (Ol Chiki): no OCR engine reads it. A page both routes read as nothing may be a
    # page in that script, so it is refused with a typed reason, not dropped as blank (#611).
    ocr = FakeOcr({(VLM, 2): _text()})  # page 3 reads empty from both routes
    deps = _deps(ocr, language_hints=("sat", "en"))
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2, 3), b"pdf", KNOWLEDGE, deps)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.LOW_QUALITY,
        ladder.SCRIPT_NOT_READ,
    )
    assert caught.value.as_record().pages == (3,)


async def test_a_blank_page_is_still_blank_when_every_configured_script_is_read() -> None:
    # Hindi is read by the vision model, so an empty page is a genuine blank page, not a gap.
    ocr = FakeOcr({(VLM, 2): _text()})
    result = await read_pages(
        _document(2, 3), b"pdf", KNOWLEDGE, _deps(ocr, language_hints=("hi", "en"))
    )
    assert result.empty_pages == 1
    assert all(b.page != 3 for b in result.document.blocks)


@pytest.mark.parametrize("number", ["12", "Page 12 of 40"])
async def test_a_page_number_alone_does_not_hide_an_unreadable_script(number: str) -> None:
    ocr = FakeOcr({(VLM, 2): _text(), (VLM, 3): _text(number), (LITE, 3): _line(number)})
    with pytest.raises(IngestionError) as caught:
        await read_pages(
            _document(2, 3), b"pdf", KNOWLEDGE, _deps(ocr, language_hints=("sat", "en"))
        )
    assert caught.value.detail_code == ladder.SCRIPT_NOT_READ
    assert caught.value.as_record().pages == (3,)


async def test_a_script_no_engine_reads_names_the_refusal_over_a_bad_scan() -> None:
    bad = _text("\n".join(["The licensee shall refund the deposit."] * 9))
    ocr = FakeOcr({(VLM, 2): bad, (LITE, 2): _line(confidence=0.3)})  # page 3 reads empty
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2, 3), b"pdf", KNOWLEDGE, _deps(ocr, language_hints=("sat",)))
    assert caught.value.detail_code == ladder.SCRIPT_NOT_READ
    assert caught.value.as_record().pages == (2, 3)


async def test_a_blank_page_is_refused_when_the_deployed_reader_lacks_the_script() -> None:
    ocr = FakeOcr(routes=frozenset({LITE}))  # line OCR alone cannot read Hindi
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(3), b"pdf", KNOWLEDGE, _deps(ocr, language_hints=("hi", "en")))
    assert caught.value.detail_code == ladder.SCRIPT_NOT_READ


def _badly(*lines: str) -> tuple[OcrRegion, ...]:
    """A line-OCR reading of `lines` that fails the quality gate (confidence 0.40)."""
    return tuple(
        OcrRegion("line", line, (100, 100 + 30 * n, 900, 125 + 30 * n), 0.40)
        for n, line in enumerate(lines)
    )


SPECKS = "A b C d e"  # five words, five characters of ink
RULED_FORM = "____ ____ ____ ____ ____"  # five words to the gate, and nothing written
NO_SPACES = "Thesecuritydepositisrefundableonclosureoftheconnectionafter"  # one word, 58 chars


@pytest.mark.parametrize("settings", [CHAT, KNOWLEDGE])
async def test_a_page_one_route_reads_empty_and_the_other_badly_is_a_failed_page(
    settings: ProfileSettings,
) -> None:
    # 20 lines line OCR could not read well are content: the vision model reading nothing
    # there does not make the page blank.
    lines = tuple(
        OcrRegion("line", f"Clause {n} of the supply code", (100, 40 * n, 900, 40 * n + 30), 0.40)
        for n in range(1, 21)
    )
    ocr = FakeOcr({(LITE, 2): lines})
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2), b"pdf", settings, _deps(ocr))
    assert sorted(ocr.calls) == [(LITE, 2), (VLM, 2)]
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.LOW_QUALITY,
        "ocr_quality",
    )
    assert caught.value.as_record().pages == (2,)


@pytest.mark.parametrize("settings", [CHAT, KNOWLEDGE])
async def test_lines_whose_spaces_were_lost_are_content_though_they_are_few_words(
    settings: ProfileSettings,
) -> None:
    # Four lines, four "words", 232 characters: counted in words this was noise, and the page
    # was kept as blank with its text gone.
    ocr = FakeOcr({(LITE, 2): _badly(*[NO_SPACES] * 4)})
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2), b"pdf", settings, _deps(ocr))
    assert sorted(ocr.calls) == [(LITE, 2), (VLM, 2)]
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.LOW_QUALITY,
        "ocr_quality",
    )
    assert caught.value.as_record().pages == (2,)
    assert NO_SPACES not in str(caught.value)


@pytest.mark.parametrize("settings", [CHAT, KNOWLEDGE])
async def test_marks_with_no_words_in_them_are_content_not_a_blank_page(
    settings: ProfileSettings,
) -> None:
    # 2,000 replacement characters hold no word, so the gate calls the reading empty; a page
    # that came back as that much of anything was not blank.
    ocr = FakeOcr({(VLM, 2): _text("\ufffd" * 2000)})
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2), b"pdf", settings, _deps(ocr))
    assert sorted(ocr.calls) == [(LITE, 2), (VLM, 2)]
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.LOW_QUALITY,
        "ocr_quality",
    )
    assert caught.value.as_record().pages == (2,)


@pytest.mark.parametrize("settings", [CHAT, KNOWLEDGE])
@pytest.mark.parametrize("marks", ["w", SPECKS, RULED_FORM, "x" * (MIN_CONTENT_CHARS - 1)])
async def test_noise_one_route_reads_badly_on_a_page_the_other_reads_empty_is_a_blank_page(
    settings: ProfileSettings, marks: str
) -> None:
    ocr = FakeOcr({(LITE, 2): _badly(marks)})
    result = await read_pages(_document(2), b"pdf", settings, _deps(ocr))
    assert sorted(ocr.calls) == [(LITE, 2), (VLM, 2)]
    assert result.empty_pages == 1
    assert set(result.routes) == {2}
    assert all(b.page != 2 for b in result.document.blocks)
    check_text_layer(result.document)


@pytest.mark.parametrize("line", ["x" * MIN_CONTENT_CHARS, "x. " * MIN_CONTENT_CHARS])
async def test_the_least_ink_that_counts_as_content_fails_the_page(line: str) -> None:
    ocr = FakeOcr({(LITE, 2): _badly(line)})
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(ocr))
    assert caught.value.as_record().pages == (2,)


async def test_spaces_and_punctuation_are_not_ink() -> None:
    # 19 letters among 60 characters: the dots, dashes and spaces around them do not count.
    marks = " ".join(["x.-"] * (MIN_CONTENT_CHARS - 1))
    result = await read_pages(
        _document(2), b"pdf", KNOWLEDGE, _deps(FakeOcr({(LITE, 2): _badly(marks)}))
    )
    assert result.empty_pages == 1


async def test_a_running_header_is_not_ink() -> None:
    # The header is dropped from the page, so it is not content the page would lose.
    regions = (
        OcrRegion("header", "The Gazette of India: Extraordinary, Part III Section 4"),
        OcrRegion("text", "\ufffd\ufffd w1", (1, 1, 9, 9)),
    )
    result = await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(FakeOcr({(VLM, 2): regions})))
    assert result.empty_pages == 1
    assert all(b.page != 2 for b in result.document.blocks)


@pytest.mark.parametrize("settings", [CHAT, KNOWLEDGE])
@pytest.mark.parametrize(
    "other", [ValueError("bad"), (OcrRegion("text", "\ufffd\ufffd\ufffd w1", (1, 1, 9, 9)),)]
)
async def test_noise_from_every_route_that_answered_is_a_blank_page_though_none_read_it_empty(
    settings: ProfileSettings, other: Exception | tuple[OcrRegion, ...]
) -> None:
    # Specks on a blank back side used to refuse the whole document unless a route happened
    # to read nothing at all.
    ocr = FakeOcr({(LITE, 2): _badly(SPECKS), (VLM, 2): other})
    result = await read_pages(_document(2), b"pdf", settings, _deps(ocr))
    assert sorted(ocr.calls) == [(LITE, 2), (VLM, 2)]
    assert result.empty_pages == 1
    assert all(b.page != 2 for b in result.document.blocks)


async def test_noise_from_the_only_route_deployed_is_a_blank_page() -> None:
    ocr = FakeOcr({(LITE, 2): _badly(RULED_FORM)}, routes=frozenset({LITE}))
    result = await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(ocr))
    assert result.empty_pages == 1
    assert result.routes == {2: LITE}


async def test_the_blank_page_is_recorded_against_the_emptiest_reading() -> None:
    ocr = FakeOcr({(VLM, 2): _text("\ufffd\ufffd\ufffd w1"), (LITE, 2): _badly("w")})
    result = await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(ocr))
    assert result.routes == {2: LITE}
    assert result.engines == ("fake-ocr_lite",)


async def test_a_page_no_route_answered_for_is_a_failed_page_not_a_blank_one() -> None:
    ocr = FakeOcr({(VLM, 2): ValueError("bad"), (LITE, 2): OverflowError("bad")})
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(ocr))
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.LOW_QUALITY,
        "ocr_quality",
    )
    assert caught.value.as_record().pages == (2,)


async def test_an_empty_reading_next_to_a_reply_that_cannot_be_understood_is_a_blank_page() -> None:
    ocr = FakeOcr({(VLM, 2): ValueError("bad")})
    result = await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(ocr))
    assert result.empty_pages == 1
    assert result.routes == {2: LITE}


Judge = Callable[..., OcrVerdict]


def _judge_that_raises(error: BaseException, *routes: PageRoute) -> Judge:
    """The quality gate, raising `error` for a reading by one of `routes`."""

    def judge(blocks: Sequence[DocBlock], *, language_hints: Sequence[str] = ()) -> OcrVerdict:
        if any(block.source_extractor in routes for block in blocks):
            raise error
        return judge_page(blocks, language_hints=language_hints)

    return judge


@pytest.mark.parametrize("error", HOSTILE)
async def test_a_reading_the_gate_cannot_judge_escalates_like_a_reply_it_cannot_read(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setattr(ladder, "judge_page", _judge_that_raises(error, VLM))
    ocr = FakeOcr({(VLM, 1): _text(), (LITE, 1): _line()})
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert ocr.calls == [(VLM, 1), (LITE, 1)]
    assert result.routes == {1: LITE}
    assert result.escalated == 1


@pytest.mark.parametrize("error", HOSTILE)
async def test_a_page_the_gate_can_judge_by_no_route_is_a_typed_refusal_with_no_text(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setattr(ladder, "judge_page", _judge_that_raises(error, VLM, LITE))
    ocr = FakeOcr({(VLM, 2): _text(), (LITE, 2): _line()})
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(ocr))
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.LOW_QUALITY,
        "ocr_quality",
    )
    assert caught.value.as_record().pages == (2,)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None  # the error that quoted the reply is gone (I-1)
    assert PAGE_TEXT not in repr(caught.value)


@pytest.mark.parametrize("error", [*OUTAGES, asyncio.CancelledError()])
async def test_only_a_bad_reply_is_caught_around_the_gate(
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    monkeypatch.setattr(ladder, "judge_page", _judge_that_raises(error, VLM))
    ocr = FakeOcr({(VLM, 1): _text(), (LITE, 1): _line()})
    with pytest.raises(type(error)):
        await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert ocr.calls == [(VLM, 1)]  # not taken for a failed reading and escalated


async def test_an_outage_is_not_a_quality_verdict() -> None:
    ocr = FakeOcr({(VLM, 1): OcrUnavailable("down")})
    with pytest.raises(OcrUnavailable):
        await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))


async def test_an_outage_on_one_page_stops_the_other_pages_before_it_propagates() -> None:
    class _NeverAnswers(FakeOcr):
        """Page 1 is an outage; every other page waits until it is cancelled."""

        def __init__(self) -> None:
            super().__init__({(VLM, 1): OcrUnavailable("down")})
            self.closed: list[int] = []

        async def read_page(
            self, image: PageImage, *, route: PageRoute, language_hints: Sequence[str]
        ) -> OcrPage:
            if image.page == 1:
                return await super().read_page(image, route=route, language_hints=language_hints)
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)  # closing the request takes a turn of the loop
                self.closed.append(image.page)
            raise AssertionError("unreachable")

    ocr = _NeverAnswers()
    deps = OcrDeps(ocr=ocr, renderer=FakePageRenderer(), concurrency=3)
    before = asyncio.all_tasks()
    with pytest.raises(OcrUnavailable):
        await read_pages(_document(1, 2, 3), b"pdf", KNOWLEDGE, deps)
    assert sorted(ocr.closed) == [2, 3]  # cancelled and finished, not left running
    assert asyncio.all_tasks() == before


async def test_a_reply_about_another_page_is_not_a_reading() -> None:
    class _WrongPage(FakeOcr):
        async def read_page(
            self, image: PageImage, *, route: PageRoute, language_hints: Sequence[str]
        ) -> OcrPage:
            page = await super().read_page(image, route=route, language_hints=language_hints)
            return replace(page, page=page.page + 1)

    with pytest.raises(IngestionError) as caught:
        await read_pages(
            _document(1, pages=1), b"pdf", KNOWLEDGE, _deps(_WrongPage({(VLM, 1): _text()}))
        )
    assert caught.value.reason is FailureReason.LOW_QUALITY


async def test_running_headers_from_ocr_are_dropped_and_counted() -> None:
    regions = (OcrRegion("header", "Gazette of India"), *_text(), OcrRegion("number", "4"))
    result = await read_pages(
        _document(1, pages=1), b"pdf", KNOWLEDGE, _deps(FakeOcr({(VLM, 1): regions}))
    )
    assert result.dropped_running == 2
    assert [b.text for b in result.document.blocks] == [SCAN_TEXT]


async def test_ocr_blocks_are_flat_so_one_outline_is_built_later() -> None:
    regions = (OcrRegion("paragraph_title", "3. Security deposit"), *_text())
    result = await read_pages(
        _document(1, pages=1), b"pdf", KNOWLEDGE, _deps(FakeOcr({(VLM, 1): regions}))
    )
    assert all(b.kind is BlockKind.PARAGRAPH and b.path == () for b in result.document.blocks)


async def test_native_text_on_an_ocr_page_is_replaced_not_duplicated() -> None:
    stamp = Block(BlockKind.PARAGRAPH, "Digitally signed by A. Kumar", 1)
    document = ParsedDocument(
        DocumentMeta("", "application/pdf", page_count=1), (stamp,), (PageFacts(1, 28, 0.9),)
    )
    result = await read_pages(document, b"pdf", KNOWLEDGE, _deps(FakeOcr({(VLM, 1): _text()})))
    assert [b.text for b in result.document.blocks] == [SCAN_TEXT]


async def test_a_block_with_no_page_number_stays_where_the_extractor_put_it() -> None:
    def native(text: str, page: int | None) -> Block:
        return Block(BlockKind.PARAGRAPH, text, page)

    blocks = (
        native("front matter", None),
        native("one a", 1),
        native("note in page one", None),
        native("one b", 1),
        native("three", 3),
        native("note after three", None),
    )
    facts = (PageFacts(1, 400, 0.0), PageFacts(2, 0, 1.0), PageFacts(3, 400, 0.0))
    document = ParsedDocument(DocumentMeta("", "application/pdf", page_count=3), blocks, facts)
    result = await read_pages(document, b"pdf", KNOWLEDGE, _deps(FakeOcr({(VLM, 2): _text()})))
    assert [b.text for b in result.document.blocks] == [
        "front matter",
        "one a",
        "note in page one",
        "one b",
        SCAN_TEXT,
        "three",
        "note after three",
    ]
    assert [(f.page, f.route, f.text_chars) for f in result.document.pages] == [
        (1, PageRoute.NATIVE, 400),
        (2, VLM, len(SCAN_TEXT)),
        (3, PageRoute.NATIVE, 400),
    ]


def _native(text: str, page: int | None) -> Block:
    return Block(BlockKind.PARAGRAPH, text, page)


async def test_a_block_with_no_page_number_follows_the_ocr_text_of_the_page_it_followed() -> None:
    # Both pages are stamped scans: the stamps are replaced, the page-less tail stays last.
    blocks = (_native("stamp one", 1), _native("stamp two", 2), _native("tail", None))
    facts = (PageFacts(1, 9, 0.9), PageFacts(2, 9, 0.9))
    document = ParsedDocument(DocumentMeta("", "application/pdf", page_count=2), blocks, facts)
    ocr = FakeOcr({(VLM, 1): _text("First scanned page of the order."), (VLM, 2): _text()})
    result = await read_pages(document, b"pdf", KNOWLEDGE, _deps(ocr))
    assert [b.text for b in result.document.blocks] == [
        "First scanned page of the order.",
        SCAN_TEXT,
        "tail",
    ]


async def test_a_note_after_a_page_ocr_replaced_stays_between_that_page_and_the_next() -> None:
    blocks = (
        _native("one", 1),
        _native("stamp two", 2),
        _native("note after two", None),
        _native("second note", None),
        _native("three", 3),
    )
    facts = (PageFacts(1, 400, 0.0), PageFacts(2, 9, 0.9), PageFacts(3, 400, 0.0))
    document = ParsedDocument(DocumentMeta("", "application/pdf", page_count=3), blocks, facts)
    result = await read_pages(document, b"pdf", KNOWLEDGE, _deps(FakeOcr({(VLM, 2): _text()})))
    assert [b.text for b in result.document.blocks] == [
        "one",
        SCAN_TEXT,
        "note after two",
        "second note",
        "three",
    ]


async def test_ocr_blocks_keep_their_reading_order_within_a_page() -> None:
    regions = tuple(
        OcrRegion("text", f"Paragraph {n} of the order.", (100, 100 * n, 900, 100 * n + 80))
        for n in (3, 1, 2)  # the reader's order, not the order down the page
    )
    ocr = FakeOcr({(VLM, 1): regions, (VLM, 3): _text()})
    result = await read_pages(_document(1, 3), b"pdf", KNOWLEDGE, _deps(ocr))
    assert [(b.page, b.text) for b in result.document.blocks] == [
        (1, "Paragraph 3 of the order."),
        (1, "Paragraph 1 of the order."),
        (1, "Paragraph 2 of the order."),
        (2, f"Page 2. {NATIVE_TEXT}"),
        (3, SCAN_TEXT),
    ]


@pytest.mark.parametrize("returned", [(1,), (1, 2, 3), (1, 1), (1, 3), ()])
async def test_a_renderer_that_does_not_return_the_pages_asked_for_refuses_the_document(
    returned: tuple[int, ...],
) -> None:
    class _Renderer(FakePageRenderer):
        def render(
            self, payload: bytes, pages: Sequence[int], *, dpi: int
        ) -> tuple[PageImage, ...]:
            return super().render(payload, returned, dpi=dpi)

    ocr = FakeOcr({(VLM, 1): _text(), (VLM, 2): _text(), (VLM, 3): _text()})
    deps = OcrDeps(ocr=ocr, renderer=_Renderer())
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(1, 2), b"pdf", KNOWLEDGE, deps)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.EXTRACTION_FAILED,
        "render_page_mismatch",
    )
    assert ocr.calls == []  # nothing is read from a reply that cannot be trusted


async def test_a_renderer_may_return_the_pages_in_another_order() -> None:
    class _Reversed(FakePageRenderer):
        def render(
            self, payload: bytes, pages: Sequence[int], *, dpi: int
        ) -> tuple[PageImage, ...]:
            return super().render(payload, pages, dpi=dpi)[::-1]

    ocr = FakeOcr({(VLM, 1): _text("First scanned page of the order."), (VLM, 2): _text()})
    deps = OcrDeps(ocr=ocr, renderer=_Reversed())
    result = await read_pages(_document(1, 2), b"pdf", KNOWLEDGE, deps)
    assert [(b.page, b.text) for b in result.document.blocks[:2]] == [
        (1, "First scanned page of the order."),
        (2, SCAN_TEXT),
    ]


async def test_the_profiles_page_cap_refuses_before_any_page_is_read() -> None:
    ocr = FakeOcr()
    settings = replace(CHAT, max_ocr_pages=2)
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(1, 2, 3), b"pdf", settings, _deps(ocr))
    assert caught.value.reason is FailureReason.TOO_MANY_PAGES
    assert caught.value.detail_code == "ocr_page_cap_exceeded"
    assert ocr.calls == []


@pytest.mark.parametrize(
    "deps",
    [
        None,
        OcrDeps(ocr=FakeOcr()),  # no renderer: a PDF's pages cannot be turned into pictures
        OcrDeps(ocr=FakeOcr(routes=frozenset()), renderer=FakePageRenderer()),
    ],
)
async def test_without_ocr_the_document_is_unchanged_and_still_refused_as_before(
    deps: OcrDeps | None,
) -> None:
    document = _document(1, 2, pages=3)
    result = await read_pages(document, b"pdf", KNOWLEDGE, deps)
    assert result.document is document
    with pytest.raises(IngestionError) as caught:
        check_text_layer(result.document)
    assert caught.value.detail_code == "needs_ocr"


async def test_only_deployed_routes_are_planned() -> None:
    ocr = FakeOcr({(LITE, 1): _line()}, routes=frozenset({LITE}))
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert ocr.calls == [(LITE, 1)]
    assert result.routes == {1: LITE}


async def test_pages_are_rendered_in_bounded_batches_at_the_configured_dpi() -> None:
    renderer = FakePageRenderer()
    ocr = FakeOcr({(VLM, n): _text() for n in range(1, 6)})
    deps = OcrDeps(ocr=ocr, renderer=renderer, dpi=150, concurrency=2)
    await read_pages(_document(1, 2, 3, 4, 5, pages=5), b"pdf", KNOWLEDGE, deps)
    assert renderer.calls == [((1, 2), 150), ((3, 4), 150), ((5,), 150)]


async def test_language_hints_reach_the_reader_and_the_script_check() -> None:
    tamil = "விநியோக கட்டணம் மற்றும் பாதுகாப்பு வைப்புத்தொகை விவரங்கள் " * 3
    ocr = FakeOcr({(VLM, 1): _text(tamil), (LITE, 1): _line()})
    result = await read_pages(
        _document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr, language_hints=("hi", "en"))
    )
    assert ocr.hints[0] == ("hi", "en")
    assert result.routes == {1: LITE}  # the vision model's Tamil was refused, line OCR accepted


async def test_an_image_file_is_its_own_page_and_needs_no_renderer() -> None:
    document = ParsedDocument(
        DocumentMeta("", "image/png", page_count=1), (), (PageFacts(1, 0, 1.0),)
    )
    ocr = FakeOcr({(LITE, 1): _line()})
    result = await read_pages(
        document, b"\x89PNG-bytes", CHAT, OcrDeps(ocr=ocr), image_size=(800, 600)
    )
    assert result.routes == {1: LITE}
    assert [b.text for b in result.document.blocks] == [SCAN_TEXT]


# ------------------------------------------------------------------------------- cross-check


async def test_knowledge_checks_a_vlm_tables_digits_against_line_ocr() -> None:
    vlm = (OcrRegion("table", TABLE_HTML, (100, 300, 900, 500)),)
    ocr = FakeOcr({(VLM, 1): vlm, (LITE, 1): TABLE_LINES})
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert ocr.calls == [(VLM, 1), (LITE, 1)]
    assert len(result.checks) == 1
    assert result.checks[0].checked
    assert not result.checks[0].mismatch
    assert result.document.blocks[0].text == "Slab: 0-50 | Rate: 1.95 | Fixed: 40"


REFUSING: Final = replace(KNOWLEDGE, hold_on_digit_mismatch=False)
"""Knowledge as the pipeline runs it where no held store is deployed."""
WRONG_TABLE = (OcrRegion("table", TABLE_HTML.replace("3.10", "3.70"), (100, 300, 900, 500)),)


async def test_a_seeded_wrong_digit_refuses_the_document_for_review() -> None:
    ocr = FakeOcr({(VLM, 1): WRONG_TABLE, (LITE, 1): TABLE_LINES})
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(1, pages=1), b"pdf", REFUSING, _deps(ocr))
    assert caught.value.reason is FailureReason.LOW_QUALITY
    assert caught.value.detail_code == "digit_mismatch"
    assert caught.value.as_record().pages == (1,)
    assert "3.70" not in str(caught.value)
    assert "3.10" not in str(caught.value)


async def test_a_profile_that_holds_keeps_the_page_and_names_its_table() -> None:
    ocr = FakeOcr({(VLM, 2): WRONG_TABLE, (LITE, 2): TABLE_LINES})
    result = await read_pages(_document(2), b"pdf", KNOWLEDGE, _deps(ocr))
    assert result.routes == {2: VLM}
    assert "3.70" in result.document.text()  # the reading is kept as the vision model gave it
    assert [(check.page, check.mismatch) for check in result.held] == [(2, True)]
    # Fractions of the rendered page (1000 x 1400 from the fake renderer), not pixels.
    assert result.held[0].bbox == pytest.approx((0.1, 300 / 1400, 0.9, 500 / 1400))
    assert result.held == tuple(check for check in result.checks if check.mismatch)


async def test_a_table_whose_digits_agree_is_not_held() -> None:
    table = (OcrRegion("table", TABLE_HTML, (100, 300, 900, 500)),)
    ocr = FakeOcr({(VLM, 1): table, (LITE, 1): TABLE_LINES})
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert result.held == ()


async def test_a_page_nothing_reads_well_refuses_even_a_document_that_holds() -> None:
    noise = _text("\n".join(["The licensee shall refund the deposit."] * 9))
    ocr = FakeOcr(
        {
            (VLM, 2): WRONG_TABLE,
            (LITE, 2): TABLE_LINES,
            (VLM, 3): noise,
            (LITE, 3): _line(confidence=0.3),
        }
    )
    with pytest.raises(IngestionError) as caught:
        await read_pages(_document(2, 3), b"pdf", KNOWLEDGE, _deps(ocr))
    # Only the page nobody could read is named: the held page is not a failure.
    assert (caught.value.detail_code, caught.value.as_record().pages) == ("ocr_quality", (3,))


async def test_chat_does_not_cross_check() -> None:
    vlm = (OcrRegion("table", TABLE_HTML.replace("3.10", "3.70"), (100, 300, 900, 500)),)
    ocr = FakeOcr({(LITE, 1): _line(confidence=0.2), (VLM, 1): vlm})
    result = await read_pages(_document(1, pages=1), b"pdf", CHAT, _deps(ocr))
    assert result.checks == ()
    assert result.routes == {1: VLM}
    assert ocr.calls == [(LITE, 1), (VLM, 1)]  # line OCR is not asked a second time


async def test_no_line_ocr_means_tables_nobody_verified_and_no_refusal() -> None:
    vlm = (OcrRegion("table", TABLE_HTML, (100, 300, 900, 500)),)
    ocr = FakeOcr({(VLM, 1): vlm}, routes=frozenset({VLM}))
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert [(check.checked, check.mismatch) for check in result.checks] == [(False, False)]
    assert result.routes == {1: VLM}
    assert ocr.calls == [(VLM, 1)]


async def test_a_line_reading_that_failed_the_gate_is_no_evidence_against_a_table() -> None:
    # One stray mark in the table's box, read with little confidence: as evidence it would
    # make every number in the table missing.
    stray = (OcrRegion("line", "l", (120, 320, 140, 350), 0.30),)
    vlm = (OcrRegion("table", TABLE_HTML, (100, 300, 900, 500)),)
    ocr = FakeOcr({(VLM, 1): vlm, (LITE, 1): stray})
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert [(check.checked, check.mismatch) for check in result.checks] == [(False, False)]


@pytest.mark.parametrize("settings", [CHAT, KNOWLEDGE])
@pytest.mark.parametrize("noise", [(), (OcrRegion("line", "A b C", (1, 1, 9, 9), 0.40),)])
async def test_a_page_with_a_text_layer_is_never_kept_as_blank(
    settings: ProfileSettings, noise: tuple[OcrRegion, ...]
) -> None:
    # Page 2 has a full text layer in a legacy font: it cannot be used, and it is not nothing.
    document = _document(pages=3)
    pages = tuple(
        replace(facts, legacy_font=True) if facts.page == 2 else facts for facts in document.pages
    )
    ocr = FakeOcr({(LITE, 2): noise})
    with pytest.raises(IngestionError) as info:
        await read_pages(replace(document, pages=pages), b"pdf", settings, _deps(ocr))
    assert (info.value.detail_code, info.value.pages) == ("ocr_quality", (2,))


async def test_a_reader_that_swallows_the_cancel_is_not_asked_for_another_read() -> None:
    class _Swallows(FakeOcr):
        async def read_page(
            self, image: PageImage, *, route: PageRoute, language_hints: Sequence[str]
        ) -> OcrPage:
            if image.page == 2:
                self.calls.append((route, 2))
                with contextlib.suppress(asyncio.CancelledError):  # what the port forbids
                    await asyncio.Event().wait()
                raise ValueError("unreadable")
            return await super().read_page(image, route=route, language_hints=language_hints)

    ocr = _Swallows({(VLM, 1): OcrUnavailable("down")})
    with pytest.raises(OcrUnavailable):
        await asyncio.wait_for(
            read_pages(_document(1, 2), b"pdf", KNOWLEDGE, _deps(ocr)), timeout=5
        )
    assert [call for call in ocr.calls if call[1] == 2] == [(VLM, 2)]


def _two_tables() -> tuple[OcrRegion, ...]:
    return (
        OcrRegion("table", TABLE_HTML, (100, 300, 900, 500)),
        OcrRegion("table", TABLE_HTML.replace("3.10", "3.70"), (100, 700, 900, 900)),
    )


def _assert_unchecked(checks: Sequence[TableCheck], tables: int) -> None:
    assert len(checks) == tables
    assert len({check.block_id for check in checks}) == tables
    assert all(check.page == 1 for check in checks)
    assert not any(check.checked or check.mismatch or check.unfinished for check in checks)


@pytest.mark.parametrize("error", HOSTILE)
async def test_tables_line_ocr_gave_no_readable_reply_for_are_reported_as_not_checked(
    error: Exception,
) -> None:
    # The table is kept, as before; what is new is that the result says nobody verified it.
    ocr = FakeOcr({(VLM, 1): _two_tables(), (LITE, 1): error})
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert ocr.calls == [(VLM, 1), (LITE, 1)]
    assert result.routes == {1: VLM}
    _assert_unchecked(result.checks, tables=2)
    assert all(check.numbers == 12 for check in result.checks)  # counted, and not compared
    assert all(check.bbox != (0.0, 0.0, 0.0, 0.0) for check in result.checks)


@pytest.mark.parametrize("error", HOSTILE)
async def test_a_cross_check_that_fails_on_the_reply_reports_the_tables_as_not_checked(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def cross_check(vlm_blocks: Sequence[DocBlock], lite: OcrPage) -> tuple[TableCheck, ...]:
        raise error

    monkeypatch.setattr(ladder, "cross_check_tables", cross_check)
    ocr = FakeOcr({(VLM, 1): _two_tables(), (LITE, 1): TABLE_LINES})
    result = await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))
    assert result.routes == {1: VLM}
    _assert_unchecked(result.checks, tables=2)


@pytest.mark.parametrize("error", OUTAGES)
async def test_an_outage_while_reading_for_the_cross_check_is_still_an_outage(
    error: Exception,
) -> None:
    ocr = FakeOcr({(VLM, 1): _two_tables(), (LITE, 1): error})
    with pytest.raises(type(error)):
        await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))


@pytest.mark.parametrize("error", [*OUTAGES, asyncio.CancelledError()])
async def test_only_a_bad_reply_is_caught_around_the_cross_check(
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    def cross_check(vlm_blocks: Sequence[DocBlock], lite: OcrPage) -> tuple[TableCheck, ...]:
        raise error

    monkeypatch.setattr(ladder, "cross_check_tables", cross_check)
    ocr = FakeOcr({(VLM, 1): _two_tables(), (LITE, 1): TABLE_LINES})
    with pytest.raises(type(error)):
        await read_pages(_document(1, pages=1), b"pdf", KNOWLEDGE, _deps(ocr))


@pytest.mark.parametrize(("dpi", "concurrency"), [(10, 2), (5000, 2), (200, 0), (200, 99)])
def test_ocr_deps_refuse_values_that_would_unbound_the_ladder(dpi: int, concurrency: int) -> None:
    with pytest.raises(ValueError, match="ocr deps"):
        OcrDeps(ocr=FakeOcr(), dpi=dpi, concurrency=concurrency)


# ---------------------------------------------------------------- a page of which little was read
TITLE = "Build Trust with Our Customers"
"""A title over a photograph. Line OCR read only the page number under it, at full confidence."""


async def test_a_reading_with_almost_nothing_in_it_is_checked_by_the_next_route() -> None:
    ocr = FakeOcr({(LITE, 1): _line("26", 1.0), (VLM, 1): _text(TITLE)})
    result = await read_pages(_document(1, pages=1), b"pdf", CHAT, _deps(ocr))
    assert ocr.calls == [(LITE, 1), (VLM, 1)]
    assert result.routes == {1: VLM}
    assert result.document.blocks[0].text == TITLE
    assert result.escalated == 1


@pytest.mark.parametrize(
    "second",
    [
        (),
        _text("p. 26"),
        _text("\n".join(["I", "II", "III", "IV", "V"] * 60)),
        _line("noise read off a photograph, unsure", 0.4),
        OcrReplyError(PAGE_TEXT),
    ],
)
async def test_a_small_reading_is_kept_when_the_next_route_finds_no_more(
    second: tuple[OcrRegion, ...] | Exception,
) -> None:
    # A divider page really does hold only its number. The second reader finding nothing,
    # looping or failing takes nothing away from a reading that passed.
    ocr = FakeOcr({(LITE, 1): _line("26", 1.0), (VLM, 1): second})
    result = await read_pages(_document(1, pages=1), b"pdf", CHAT, _deps(ocr))
    assert result.routes == {1: LITE}
    assert [b.text for b in result.document.blocks] == ["26"]
    assert result.empty_pages == 0


async def test_a_small_reading_is_kept_when_there_is_no_other_route() -> None:
    ocr = FakeOcr({(LITE, 1): _line("26", 1.0)}, routes=frozenset({LITE}))
    result = await read_pages(_document(1, pages=1), b"pdf", CHAT, _deps(ocr))
    assert result.routes == {1: LITE}


def _broken_hindi() -> ParsedDocument:
    """One page whose text layer has spaces inside its Hindi words, and one scan."""
    text = "नि यमि त कर्मचा री को वर्ष में 30 दि न का अर्जि त अवका श मि लता है। " * 5
    document = _document(2, pages=2)
    return replace(
        document,
        blocks=(Block(BlockKind.PARAGRAPH, text, 1),),
        pages=(PageFacts(1, len(text), 0.0), document.pages[1]),
    )


async def test_broken_hindi_goes_only_to_the_reader_that_can_read_hindi() -> None:
    """Line OCR reads no Devanagari and is sure of what it returns, so it is not asked."""
    text = "नियमित कर्मचारी को वर्ष में 30 दिन का अर्जित अवकाश मिलता है।"
    ocr = FakeOcr({(VLM, 1): _text(text), (LITE, 1): _line(), (LITE, 2): _line()})
    result = await read_pages(_broken_hindi(), b"pdf", CHAT, _deps(ocr))
    assert sorted(ocr.calls) == [(LITE, 2), (VLM, 1)]
    assert result.routes == {1: VLM, 2: LITE}


async def test_a_page_of_broken_hindi_is_not_replaced_by_a_reading_of_almost_nothing() -> None:
    ocr = FakeOcr({(VLM, 1): _text("26"), (LITE, 2): _line()})
    with pytest.raises(IngestionError) as refused:
        await read_pages(_broken_hindi(), b"pdf", CHAT, _deps(ocr))
    assert refused.value.reason is FailureReason.LOW_QUALITY


async def test_broken_hindi_keeps_its_text_layer_when_only_line_ocr_is_deployed() -> None:
    ocr = FakeOcr({(LITE, 2): _line()}, routes=frozenset({LITE}))
    document = _broken_hindi()
    result = await read_pages(document, b"pdf", CHAT, _deps(ocr))
    assert ocr.calls == [(LITE, 2)]
    assert result.document.blocks[0] == document.blocks[0]
    assert result.document.pages[0].route is PageRoute.NATIVE  # so the text-layer check sees it
