"""Pictures inside slide decks and Word files, read by OCR.

The document's own text is already read when this runs, so a picture is an extra, and nothing
here refuses a document on its own:

- a picture that reads well adds its text where the picture sits;
- a picture with no text in it (a photo, a logo) adds nothing;
- a picture no route reads well, or whose table numbers the two readers disagree on, is left
  out and counted. Leaving it out is what happened to every picture before this module; text
  that may be wrong is not an improvement on that.

Which pictures are sent is decided from the numbers the extractor measured (`PictureRef`):
never an icon, a bullet, a picture repeated across the deck, or a format OCR cannot take. A
lane may also bound how many it reads and for how long (`max_ocr_pages`, `picture_seconds`);
the largest pictures are read first, because a scanned table is large and a decoration is not.

Counts only leave this module: no picture, no text and no name is logged (I-1).
"""

from __future__ import annotations

import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Final

from utinix.lens.internal.boxes import clamp_box
from utinix.lens.internal.docir import blocks_from_docir
from utinix.lens.internal.extractors.office_pictures import (
    MAX_PICTURE_BATCH_BYTES,
    MAX_PICTURE_BYTES,
    MAX_PICTURE_PIXELS,
)
from utinix.lens.internal.failures import IngestionError
from utinix.lens.internal.ladder import OcrDeps, PageOutcome, ocr_routes, read_images
from utinix.lens.internal.model import Block, Box, ParsedDocument, PictureRef
from utinix.lens.internal.profiles import ProfileSettings
from utinix.lens.ports import MAX_PICTURES_PER_READ
from utinix.pulse import METRICS

MIN_SHORT_PIXELS: Final = 40
MIN_LONG_PIXELS: Final = 150
"""Below these a picture is an icon or a rule: a line of 8 pt text is about 30 pixels tall at
the resolution a page is read at, and needs room for more than one word."""
MIN_SHOWN_EMU: Final = 548_640
"""0.6 inch (914,400 EMU to the inch). Shown smaller than that on its shorter side, a picture
is a bullet, a signature mark or an icon, whatever its pixels."""
REPEATED_USES: Final = 3
"""A picture on this many slides, or in this many places, is a logo or a background."""
_BATCH_BYTES: Final = MAX_PICTURE_BATCH_BYTES * 3 // 4  # room under the reader's own cap


def skip_reason(ref: PictureRef) -> str:
    """Why a picture is not sent to OCR, or "" when it is. A fixed code, never content."""
    if ref.format == "other" or not ref.width:
        return "unsupported"
    if ref.size_bytes > MAX_PICTURE_BYTES or ref.width * ref.height > MAX_PICTURE_PIXELS:
        return "too_large"
    short, long = sorted((ref.width, ref.height))
    if short < MIN_SHORT_PIXELS or long < MIN_LONG_PIXELS:
        return "too_small"
    if ref.extent is not None and min(ref.extent) < MIN_SHOWN_EMU:
        return "too_small"
    if ref.uses >= REPEATED_USES:
        return "repeated"
    return ""


def readable_pictures(document: ParsedDocument) -> tuple[PictureRef, ...]:
    """The pictures of `document` worth sending to OCR, in reading order."""
    return tuple(ref for ref in document.pictures if not skip_reason(ref))


@dataclass(frozen=True, slots=True)
class PictureResult:
    """The document with its pictures' text in place, and what happened. Counts only."""

    document: ParsedDocument
    read: int = 0
    """Pictures whose text was added."""
    unsure: int = 0
    """Of those, the ones the reader was guessing at."""
    without_text: int = 0
    """Pictures read that hold no text: nothing to add."""
    unread: int = 0
    """Pictures left out: no route read them well, their table numbers did not agree, or the
    file could not give their bytes."""
    skipped: int = 0
    """Pictures never sent (`skip_reason`)."""
    not_sent: int = 0
    """Readable pictures past what the lane reads in number or in time."""
    needs_ocr: int = 0
    """Readable pictures nobody could read: no OCR, or no picture reader, is deployed."""
    engines: tuple[str, ...] = ()

    @property
    def lost(self) -> int:
        """Pictures that may hold text the document does not have."""
        return self.unread + self.not_sent + self.needs_ocr


async def read_pictures(
    document: ParsedDocument, payload: bytes, settings: ProfileSettings, deps: OcrDeps | None
) -> PictureResult:
    """Read by OCR the pictures of `document` worth reading and put their text in place.

    The returned document has no `pictures` left: they are either text now or accounted for in
    the counts. Never raises for a picture. Transport errors from the OCR port and an
    unavailable parser sandbox propagate, as they do for a page.
    """
    if not document.pictures:
        return PictureResult(document)
    wanted = readable_pictures(document)
    skipped = len(document.pictures) - len(wanted)
    bare = replace(document, pictures=())
    _count("picture_skipped", skipped)
    if deps is None or deps.pictures is None or not ocr_routes(settings, deps):
        return PictureResult(bare, skipped=skipped, needs_ocr=len(wanted))

    pictures, deps = deps.pictures, deps.for_document()
    chosen = _within_count(wanted, settings.max_ocr_pages)
    # A table whose numbers disagree is left out here, whatever the lane does with a page.
    strict = replace(settings, hold_on_digit_mismatch=False)
    stop_at = None if settings.picture_seconds is None else _now() + settings.picture_seconds
    text: dict[int, tuple[Block, ...]] = {}
    engines: dict[str, None] = {}
    sent = without_text = unread = unsure = 0
    for batch in _batches(chosen, deps.concurrency):
        if stop_at is not None and _now() > stop_at:
            break
        sent += len(batch)
        ids = [ref.media for ref in batch]
        try:
            images = await pictures.read(payload, ids)
        except IngestionError:
            unread += len(batch)  # a picture the file cannot give is that picture's loss
            continue
        if [image.page for image in images] != ids:
            unread += len(batch)
            continue
        for outcome in await read_images(deps, strict, images):
            blocks = _blocks(outcome)
            if blocks is None:
                unread += 1
            elif not blocks:
                without_text += 1
            else:
                text[outcome.page] = blocks
                engines[outcome.engine] = None
                unsure += outcome.unsure
    not_sent = len(wanted) - sent
    _count("picture_read", len(text))
    _count("picture_without_text", without_text)
    _count("picture_unread", unread)
    _count("picture_not_sent", not_sent)
    return PictureResult(
        document=_place(document, text),
        read=len(text),
        unsure=unsure,
        without_text=without_text,
        unread=unread,
        skipped=skipped,
        not_sent=not_sent,
        engines=tuple(engine for engine in engines if engine),
    )


def _now() -> float:
    return time.monotonic()


def _count(finding: str, count: int) -> None:
    if count:
        METRICS.lens_quality_finding(finding, count)


def _within_count(wanted: Sequence[PictureRef], limit: int | None) -> list[PictureRef]:
    """At most `limit` pictures, the largest ones, still in reading order."""
    if limit is None or len(wanted) <= limit:
        return list(wanted)
    largest = sorted(wanted, key=lambda ref: ref.width * ref.height, reverse=True)[:limit]
    keep = {ref.media for ref in largest}
    return [ref for ref in wanted if ref.media in keep]


def _batches(refs: Sequence[PictureRef], size: int) -> Iterator[list[PictureRef]]:
    """Pictures a few at a time: no more than are read at once, than one reader call takes, or
    than fit in memory together."""
    batch: list[PictureRef] = []
    held = 0
    for ref in refs:
        if batch and (
            len(batch) >= min(size, MAX_PICTURES_PER_READ) or held + ref.size_bytes > _BATCH_BYTES
        ):
            yield batch
            batch, held = [], 0
        batch.append(ref)
        held += ref.size_bytes
    if batch:
        yield batch


def _blocks(outcome: PageOutcome) -> tuple[Block, ...] | None:
    """The text of one picture: None when it could not be read, empty when it holds none."""
    if outcome.failed or outcome.route is None:
        return None
    if outcome.empty:
        return ()
    try:
        blocks, _running = blocks_from_docir(outcome.blocks, flat=True)
    except IngestionError:
        return None  # a table too large to render: the picture is left out, not the document
    return tuple(block for block in blocks if block.text.strip())


def _place(document: ParsedDocument, text: dict[int, tuple[Block, ...]]) -> ParsedDocument:
    """Each picture's blocks where the picture sits: after the blocks that came before it."""
    last = len(document.blocks)
    before: dict[int, list[Block]] = {}
    for ref in document.pictures:  # reading order, so two pictures in one place keep theirs
        blocks = text.get(ref.media, ())
        if blocks:
            before.setdefault(min(ref.after, last), []).extend(
                _located(block, ref) for block in blocks
            )
    out: list[Block] = []
    for index, block in enumerate(document.blocks):
        out.extend(before.get(index, ()))
        out.append(block)
    out.extend(before.get(last, ()))
    return replace(document, blocks=tuple(out), pictures=())


def _located(block: Block, ref: PictureRef) -> Block:
    """A block read from a picture, on the slide the picture is on (a Word file has no pages).

    Its boxes are fractions of the picture; they become fractions of the slide when the file
    says where the picture sits, and are dropped when it does not.
    """
    frame = ref.box
    if frame is None:
        return replace(block, page=ref.page, boxes=())
    boxes = (_inside(box, frame) for box in block.boxes)
    return replace(block, page=ref.page, boxes=tuple(box for box in boxes if box is not None))


def _inside(box: Box, frame: Box) -> Box | None:
    width, height = frame.x1 - frame.x0, frame.y1 - frame.y0
    return clamp_box(
        frame.page,
        frame.x0 + box.x0 * width,
        frame.y0 + box.y0 * height,
        frame.x0 + box.x1 * width,
        frame.y0 + box.y1 * height,
    )
