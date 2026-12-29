"""Handwriting in Chat: line OCR reads print and only guesses at handwriting, so a page with
lines it is unsure of goes on to the vision model (`ocr_quality.has_unsure_lines`)."""

from __future__ import annotations

import pytest

from utinix.lens.api import (
    CHAT,
    DocumentMeta,
    OcrDeps,
    OcrRegion,
    PageFacts,
    PageRoute,
    ParsedDocument,
    read_pages,
)
from utinix.lens.fakes import FakeOcr, FakePageRenderer
from utinix.lens.internal.ladder import LadderResult
from utinix.lens.internal.ocr_quality import has_unsure_lines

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


async def _read(ocr: FakeOcr) -> LadderResult:
    meta = DocumentMeta("", "application/pdf", page_count=1)
    document = ParsedDocument(meta, (), (PageFacts(1, 0, 1.0),))
    return await read_pages(document, b"pdf", CHAT, OcrDeps(ocr=ocr, renderer=FakePageRenderer()))


async def test_a_page_with_unsure_lines_is_read_by_the_vision_model() -> None:
    ocr = FakeOcr({(LITE, 1): _lines(0.98, 0.98, 0.98, 0.84), (VLM, 1): _vlm(NOTE)})
    result = await _read(ocr)
    assert result.routes == {1: VLM}
    assert result.document.blocks[0].text == NOTE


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
