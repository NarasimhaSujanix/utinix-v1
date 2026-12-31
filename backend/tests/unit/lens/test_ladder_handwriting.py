"""Handwriting in Chat: line OCR reads print and only guesses at handwriting, so a page with
lines it is unsure of goes on to the vision model (`ocr_quality.has_unsure_lines`)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import pytest

from utinix.lens.api import (
    CHAT,
    DocumentMeta,
    OcrDeps,
    OcrPage,
    OcrRegion,
    PageFacts,
    PageImage,
    PageRoute,
    ParsedDocument,
    read_pages,
)
from utinix.lens.fakes import FakeOcr, FakePageRenderer
from utinix.lens.internal import ladder
from utinix.lens.internal.ladder import LadderResult
from utinix.lens.internal.ocr_quality import has_unsure_lines
from utinix.lens.ports import OcrUnavailable

LITE, VLM = PageRoute.OCR_LITE, PageRoute.OCR_VLM
PRINT = "The approver must be at least one level above the requester"
NOTE = "Approved for release after the meter is tested on Monday"


def _lines(*scores: float) -> tuple[OcrRegion, ...]:
    return tuple(
        OcrRegion("line", f"Clause {n}: {PRINT}", (100, 100 + 40 * n, 900, 130 + 40 * n), score)
        for n, score in enumerate(scores)
    )


def _vlm(text: str) -> tuple[OcrRegion, ...]:
    return (OcrRegion("text", text, (100, 100, 900, 220), None),)


async def _read(ocr: FakeOcr, pages: int = 1) -> LadderResult:
    meta = DocumentMeta("", "application/pdf", page_count=pages)
    facts = tuple(PageFacts(page, 0, 1.0) for page in range(1, pages + 1))
    document = ParsedDocument(meta, (), facts)
    return await read_pages(document, b"pdf", CHAT, OcrDeps(ocr=ocr, renderer=FakePageRenderer()))


async def test_a_page_with_unsure_lines_is_read_by_the_vision_model() -> None:
    whole = f"{PRINT}. {PRINT}. {PRINT}. {NOTE}"
    ocr = FakeOcr({(LITE, 1): _lines(0.98, 0.98, 0.98, 0.84), (VLM, 1): _vlm(whole)})
    result = await _read(ocr)
    assert result.routes == {1: VLM}
    assert result.document.blocks[0].text == whole


async def test_a_vision_reading_without_the_print_does_not_replace_the_page() -> None:
    # The note alone passes the gate, and three printed lines would be gone without a trace.
    ocr = FakeOcr({(LITE, 1): _lines(0.98, 0.98, 0.98, 0.84), (VLM, 1): _vlm(NOTE)})
    result = await _read(ocr)
    assert result.routes == {1: LITE}
    assert PRINT in result.document.blocks[0].text


async def test_guesses_at_handwriting_do_not_hold_the_page_back() -> None:
    # Line OCR makes much of a page of handwriting; only what it was sure of counts against.
    ocr = FakeOcr({(LITE, 1): _lines(0.98, *[0.82] * 9), (VLM, 1): _vlm(NOTE)})
    assert (await _read(ocr)).routes == {1: VLM}


async def test_a_vision_model_that_is_down_costs_a_read_page_nothing() -> None:
    lines = _lines(0.98, 0.98, 0.98, 0.84)
    down = {(VLM, page): OcrUnavailable("down") for page in range(1, 7)}
    ocr = FakeOcr({**{(LITE, page): lines for page in range(1, 7)}, **down})
    result = await _read(ocr, pages=6)
    assert result.routes == dict.fromkeys(range(1, 7), LITE)
    # The pages of the first batch asked; no later one waits for a reader that is down.
    assert len([call for call in ocr.calls if call[0] is VLM]) <= 2


async def test_a_vision_model_that_is_down_is_still_an_outage_for_an_unread_page() -> None:
    with pytest.raises(OcrUnavailable):
        await _read(FakeOcr({(VLM, 1): OcrUnavailable("down")}))


class _SlowVision(FakeOcr):
    async def read_page(
        self, image: PageImage, *, route: PageRoute, language_hints: Sequence[str]
    ) -> OcrPage:
        if route is VLM:
            self.calls.append((route, image.page))
            await asyncio.sleep(30)
        return await super().read_page(image, route=route, language_hints=language_hints)


async def test_a_slow_vision_model_does_not_use_up_the_chats_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ladder.SecondOpinions.__init__, "__defaults__", (0.05,))
    pages = range(1, 9)
    ocr = _SlowVision({(LITE, page): _lines(0.98, 0.98, 0.98, 0.84) for page in pages})
    async with asyncio.timeout(5):
        result = await _read(ocr, pages=8)
    assert result.routes == dict.fromkeys(pages, LITE)
    assert len([call for call in ocr.calls if call[0] is VLM]) <= 2


async def test_the_job_deadline_still_ends_a_second_reading() -> None:
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await _read(_SlowVision({(LITE, 1): _lines(0.98, 0.98, 0.98, 0.84)}))


async def test_a_printed_page_stays_with_line_ocr() -> None:
    ocr = FakeOcr({(LITE, 1): _lines(*[0.98] * 19, 0.7)})
    assert (await _read(ocr)).routes == {1: LITE}
    assert ocr.calls == [(LITE, 1)]


@pytest.mark.parametrize("worse", [(), _vlm("\ufffd" * 200)])
async def test_the_line_reading_is_kept_when_the_vision_model_does_no_better(
    worse: tuple[OcrRegion, ...],
) -> None:
    ocr = FakeOcr({(LITE, 1): _lines(0.98, 0.98, 0.98, 0.84), (VLM, 1): worse})
    assert (await _read(ocr)).routes == {1: LITE}


async def test_the_line_reading_is_kept_when_it_is_the_only_reader() -> None:
    ocr = FakeOcr({(LITE, 1): _lines(0.98, 0.98, 0.98, 0.84)}, routes=frozenset({LITE}))
    assert (await _read(ocr)).routes == {1: LITE}


def test_lines_without_a_score_say_nothing() -> None:
    assert not has_unsure_lines([])
    assert not has_unsure_lines([None, None])
    assert has_unsure_lines([None, 0.5])
