"""Pictures inside slide decks and Word files: which are read, where their text goes, and
what a picture that cannot be read does to the document (nothing, unless it is all there is)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from utinix.lens.api import (
    CHAT,
    KNOWLEDGE,
    Block,
    BlockKind,
    DocumentMeta,
    ExtractorRegistry,
    ExtractorUnavailable,
    FailureReason,
    IngestionError,
    JobState,
    OcrDeps,
    OcrRegion,
    PageRoute,
    ParsedDocument,
    Profile,
    ingest_object,
)
from utinix.lens.fakes import REDACTION, FakeOcr, FakePageRenderer, FakePictureReader
from utinix.lens.internal import pictures
from utinix.lens.internal.model import Box, PictureRef
from utinix.lens.internal.pictures import read_pictures, readable_pictures, skip_reason

from .test_pipeline_profiles import (
    PDF,
    SCAN,
    TABLE,
    TABLE_LINES,
    PdfStub,
    _deps,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _job,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _stored,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
)

LITE, VLM = PageRoute.OCR_LITE, PageRoute.OCR_VLM
BEFORE = "The licensee shall publish the tariff schedule on its website every year."
AFTER = "Consumers may write to the forum within thirty days of the order."
NOISE = "\n".join(["The licensee shall refund the deposit."] * 9)
"""Text the quality gate fails on every route: a reading nobody should index."""


def _ref(media: int, **changes: object) -> PictureRef:
    """A large PNG after the first block, unless `changes` say otherwise."""
    ref = PictureRef(media=media, after=1, width=1600, height=900, size_bytes=200_000, format="png")
    return replace(ref, **changes)


def _deck(*refs: PictureRef, text: bool = True) -> ParsedDocument:
    blocks = (
        (Block(BlockKind.PARAGRAPH, BEFORE, 1), Block(BlockKind.PARAGRAPH, AFTER, 2))
        if text
        else ()
    )
    meta = DocumentMeta("", "application/pdf")
    return ParsedDocument(meta, blocks, pictures=refs)


def _text(content: str = SCAN) -> tuple[OcrRegion, ...]:
    return (OcrRegion("text", content, (100, 100, 900, 220)),)


def _ocr(
    answers: dict[tuple[PageRoute, int], tuple[OcrRegion, ...] | Exception],
    reader: FakePictureReader | None = None,
    concurrency: int = 2,
) -> OcrDeps:
    return OcrDeps(
        ocr=FakeOcr(answers),
        renderer=FakePageRenderer(),
        concurrency=concurrency,
        pictures=reader or FakePictureReader(),
    )


# ------------------------------------------------------------------------------- selection


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({}, ""),
        ({"format": "jpeg"}, ""),
        ({"format": "other"}, "unsupported"),
        ({"width": 0, "height": 0}, "unsupported"),  # the header gave no size
        ({"width": 30, "height": 900}, "too_small"),  # a rule
        ({"width": 120, "height": 120}, "too_small"),  # an icon
        ({"extent": (5_000_000, 300_000)}, "too_small"),  # shown a third of an inch tall
        ({"extent": (5_000_000, 3_000_000)}, ""),
        ({"uses": 3}, "repeated"),  # a logo on every slide
        ({"uses": 2}, ""),
        ({"size_bytes": 17 * 1024 * 1024}, "too_large"),
        ({"width": 10_000, "height": 9_000}, "too_large"),
    ],
)
def test_only_pictures_that_can_hold_readable_text_are_sent(
    changes: dict[str, object], reason: str
) -> None:
    assert skip_reason(_ref(1, **changes)) == reason


def test_the_pictures_to_read_keep_their_reading_order() -> None:
    deck = _deck(_ref(3), _ref(1, uses=5), _ref(2))
    assert [ref.media for ref in readable_pictures(deck)] == [3, 2]


# ------------------------------------------------------------------------------- placement


async def test_a_pictures_text_goes_where_the_picture_sits_on_its_slide() -> None:
    frame = Box(2, 0.5, 0.5, 1.0, 1.0)
    deck = _deck(_ref(1, after=1, page=2, box=frame))
    reader = FakePictureReader(width=1000, height=1000)
    result = await read_pictures(deck, b"deck", CHAT, _ocr({(LITE, 1): _text()}, reader))
    assert [block.text for block in result.document.blocks] == [BEFORE, SCAN, AFTER]
    placed = result.document.blocks[1]
    assert placed.page == 2
    # The region is (0.1, 0.1)-(0.9, 0.22) of the picture; the picture is the slide's lower
    # right quarter, so on the slide the text is here:
    assert placed.boxes == (Box(2, 0.55, 0.55, 0.95, 0.61),)
    assert (result.read, result.document.pictures) == (1, ())


async def test_a_picture_in_a_word_file_has_no_page_and_no_boxes() -> None:
    deck = _deck(_ref(1, after=2))
    result = await read_pictures(deck, b"docx", CHAT, _ocr({(LITE, 1): _text()}))
    assert [block.text for block in result.document.blocks] == [BEFORE, AFTER, SCAN]
    assert (result.document.blocks[2].page, result.document.blocks[2].boxes) == (None, ())


async def test_two_pictures_in_one_place_keep_their_order() -> None:
    deck = _deck(_ref(2, after=0), _ref(1, after=0))
    ocr = _ocr(
        {
            (LITE, 2): _text("First picture: the deposit is refundable on closure."),
            (LITE, 1): _text("Second picture: dues are payable within fifteen days."),
        }
    )
    result = await read_pictures(deck, b"deck", CHAT, ocr)
    texts = [block.text for block in result.document.blocks]
    assert [text.split(":")[0] for text in texts[:2]] == ["First picture", "Second picture"]
    assert texts[2:] == [BEFORE, AFTER]


# ---------------------------------------------------------------- pictures that add nothing


async def test_a_photo_with_no_text_adds_nothing() -> None:
    deck = _deck(_ref(1))
    result = await read_pictures(deck, b"deck", CHAT, _ocr({}))
    assert [block.text for block in result.document.blocks] == [BEFORE, AFTER]
    assert (result.read, result.without_text, result.lost) == (0, 1, 0)


async def test_a_picture_no_route_reads_well_is_left_out_and_counted() -> None:
    deck = _deck(_ref(1), _ref(2))
    ocr = _ocr({(LITE, 1): _text(NOISE), (VLM, 1): _text(NOISE), (LITE, 2): _text()})
    result = await read_pictures(deck, b"deck", CHAT, ocr)
    assert [block.text for block in result.document.blocks] == [BEFORE, SCAN, AFTER]
    assert (result.read, result.unread, result.lost) == (1, 1, 1)


async def test_a_picture_table_whose_digits_disagree_is_left_out_even_where_pages_are_held() -> (
    None
):
    assert KNOWLEDGE.hold_on_digit_mismatch
    table = (OcrRegion("table", TABLE, (100, 300, 900, 500)),)
    deck = _deck(_ref(1))
    result = await read_pictures(
        deck, b"deck", KNOWLEDGE, _ocr({(VLM, 1): table, (LITE, 1): TABLE_LINES})
    )
    assert [block.text for block in result.document.blocks] == [BEFORE, AFTER]
    assert (result.read, result.unread) == (0, 1)


async def test_a_picture_the_file_cannot_give_costs_only_its_batch() -> None:
    reader = FakePictureReader(
        failing={2: IngestionError(FailureReason.TOO_LARGE, "picture_byte_cap")}
    )
    deck = _deck(_ref(1), _ref(2), _ref(3))
    ocr = _ocr({(LITE, 1): _text(), (LITE, 3): _text()}, reader, concurrency=1)
    result = await read_pictures(deck, b"deck", CHAT, ocr)
    assert reader.calls == [(1,), (2,), (3,)]
    assert (result.read, result.unread) == (2, 1)


async def test_an_unavailable_sandbox_is_an_outage_not_a_lost_picture() -> None:
    reader = FakePictureReader(failing={1: ExtractorUnavailable("parser_unavailable")})
    with pytest.raises(ExtractorUnavailable):
        await read_pictures(_deck(_ref(1)), b"deck", CHAT, _ocr({}, reader))


async def test_without_ocr_the_pictures_are_counted_as_needing_it() -> None:
    deck = _deck(_ref(1), _ref(2, uses=4))
    result = await read_pictures(deck, b"deck", CHAT, None)
    assert [block.text for block in result.document.blocks] == [BEFORE, AFTER]
    assert (result.needs_ocr, result.skipped, result.document.pictures) == (1, 1, ())
    no_reader = OcrDeps(ocr=FakeOcr({}), renderer=FakePageRenderer())
    assert (await read_pictures(deck, b"deck", CHAT, no_reader)).needs_ocr == 1


# ----------------------------------------------------------------------------------- limits


async def test_a_lane_that_caps_ocr_pages_reads_the_largest_pictures() -> None:
    settings = replace(CHAT, max_ocr_pages=2)
    reader = FakePictureReader()
    deck = _deck(_ref(1, width=400, height=300), _ref(2), _ref(3, width=2000, height=1500))
    ocr = _ocr({(LITE, 2): _text(), (LITE, 3): _text()}, reader)
    result = await read_pictures(deck, b"deck", settings, ocr)
    assert reader.calls == [(2, 3)]
    assert (result.read, result.not_sent) == (2, 1)


async def test_pictures_are_read_a_few_at_a_time() -> None:
    reader = FakePictureReader()
    deck = _deck(*(_ref(n) for n in range(1, 6)))
    await read_pictures(deck, b"deck", KNOWLEDGE, _ocr({}, reader, concurrency=2))
    assert reader.calls == [(1, 2), (3, 4), (5,)]


async def test_large_pictures_are_not_held_in_memory_together() -> None:
    reader = FakePictureReader()
    big = 15 * 1024 * 1024
    deck = _deck(*(_ref(n, size_bytes=big) for n in range(1, 6)))
    await read_pictures(deck, b"deck", KNOWLEDGE, _ocr({}, reader, concurrency=8))
    assert reader.calls == [(1, 2, 3), (4, 5)]


async def test_chat_stops_reading_pictures_when_its_time_for_them_is_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert CHAT.picture_seconds == 25.0
    assert KNOWLEDGE.picture_seconds is None
    clock = iter([0.0, 10.0, 30.0, 60.0])
    monkeypatch.setattr(pictures, "_now", lambda: next(clock))
    reader = FakePictureReader()
    deck = _deck(*(_ref(n) for n in range(1, 7)))
    ocr = _ocr({(LITE, 1): _text()}, reader)
    result = await read_pictures(deck, b"deck", CHAT, ocr)
    assert reader.calls == [(1, 2)]  # started at 0; the second batch would start at 30
    assert (result.read, result.without_text, result.not_sent) == (1, 1, 4)


@pytest.mark.parametrize("bad", [0.0, -1.0, float("inf"), float("nan")])
def test_a_picture_time_that_bounds_nothing_is_refused(bad: float) -> None:
    with pytest.raises(ValueError, match="profile settings"):
        replace(CHAT, picture_seconds=bad)


# ------------------------------------------------------------------------- in the pipeline


def _registry(document: ParsedDocument) -> ExtractorRegistry:
    return ExtractorRegistry((PdfStub(document),))


async def test_text_read_from_a_picture_is_masked_and_stored_with_the_rest() -> None:
    deps = _deps(PDF, _registry(_deck(_ref(1))), ocr=_ocr({(VLM, 1): _text()}))
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.SUCCEEDED
    stored = " ".join(_stored(deps))
    assert "security deposit is refundable" in stored
    assert REDACTION in stored
    assert "9012" not in stored  # the Aadhaar in the picture never reaches the store (I-6)


async def test_an_unreadable_picture_does_not_refuse_a_document_with_text() -> None:
    ocr = _ocr({(VLM, 1): _text(NOISE), (LITE, 1): _text(NOISE)})
    deps = _deps(PDF, _registry(_deck(_ref(1))), ocr=ocr)
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.SUCCEEDED
    assert NOISE.splitlines()[0] not in " ".join(_stored(deps))


@pytest.mark.parametrize(
    ("ocr", "reason", "detail"),
    [
        (None, FailureReason.EXTRACTION_FAILED, "needs_ocr"),
        (
            _ocr({(VLM, 1): _text(NOISE), (LITE, 1): _text(NOISE)}),
            FailureReason.LOW_QUALITY,
            "picture_quality",
        ),
        (_ocr({}), FailureReason.EMPTY_DOCUMENT, "no_extractable_text"),  # photos, no text
    ],
)
async def test_a_file_that_is_only_pictures_says_why_nothing_was_read(
    ocr: OcrDeps | None, reason: FailureReason, detail: str
) -> None:
    deps = _deps(PDF, _registry(_deck(_ref(1), text=False)), ocr=ocr)
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code) == (reason, detail)
    assert _stored(deps) == []


async def test_a_file_that_is_only_pictures_is_read_from_them() -> None:
    deps = _deps(PDF, _registry(_deck(_ref(1), _ref(2), text=False)), ocr=_ocr({(VLM, 2): _text()}))
    result = await ingest_object(deps, _job(Profile.KNOWLEDGE))
    assert result.state is JobState.SUCCEEDED
    assert "security deposit" in " ".join(_stored(deps))
