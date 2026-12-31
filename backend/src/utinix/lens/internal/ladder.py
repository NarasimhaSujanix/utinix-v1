"""The OCR ladder: read each page that has no usable text layer, and escalate once.

A PDF is routed page by page. The quality check (`quality.ocr_reasons`) names the pages whose
text layer is missing or useless (a scan, a stamped scan, outlines, a legacy font, garbage,
Hindi with spaces inside its words);
every other page keeps its native text. For each named page:

1. Render it to a picture (in the parser sandbox: rendering reads the hostile file).
2. Read it by the profile's first OCR route.
3. Judge what came back (`ocr_quality.judge_page`). If it fails, read it once by the next
   route. Chat tries line OCR first (fast) and the vision model second; Knowledge the reverse.
   A page of broken Hindi is read by the vision model only: line OCR cannot read Devanagari and is
   sure of what it returns. Without a vision model its text layer stays as it is.
   A reading that passes but holds almost nothing (less than `MIN_CONTENT_CHARS` of ink) is
   checked the same way: line OCR that finds only the page number under a title set over a
   photograph is as sure of it as of a full page. The next route's reading is taken if it
   passes and holds more; otherwise the small one stands, because a divider page really does
   hold only a number, and a second reader's noise is no evidence against it. Where the page
   has one route only, a small reading of a page with a full text layer is a failure.
   So is a reading line OCR was unsure of in places (`has_unsure_lines`): that is handwriting,
   Hindi or a formula among the print. The vision model's reading is taken if it passes and
   holds at least half of what line OCR was sure of: a few words are no reading of a page of
   print. The page has a reading already, so a vision model that is down or slow costs it
   nothing: it stands, and `SECOND_OPINION_SECONDS` bounds the wait over the whole document.
4. When no route's reading passes, the ink on the readings decides (`MIN_CONTENT_CHARS`):
   the characters that are neither whitespace nor punctuation. A reading with that much ink
   is content, and the page is a failed page whatever the other route said: keeping it as
   blank would drop that content with no trace. Less is noise (specks on a blank back side,
   the rules of an empty form), and a page whose readings are all empty or noise is a blank
   page: kept, with no text. The exception is a deployment configured for a script no engine
   reads (Santali, Manipuri): there such a page is refused (`script_not_read`) instead, because
   it may hold that unreadable script and a silent blank would drop it with no trace (ADR 0034).
   Ink is counted, not words: lines whose spaces were lost are few
   words and a full page, and five specks are five words and nothing. Two pages are failed
   and not blank: one no route answered for with a reply that could be understood, since
   nothing says it is blank, and one whose own text layer holds that much ink. That layer
   cannot be used (a legacy font, garbage), but it says there is something on the page.
5. Knowledge only: a table the vision model read has its numbers compared with line OCR of
   the same page (`crosscheck`). Disagreement fails the page. When the comparison could not
   be made (line OCR is not deployed, its reply could not be understood, or its reading did
   not pass the gate and so is no evidence) the table is kept and reported as not checked
   (`LadderResult.checks`), so an unverified table is never taken for a verified one.

A few failed pages do not cost a Knowledge document the others: up to `max_unread_share` of its
pages are left out, with whatever their useless text layer held, and named in
`LadderResult.unread`, so the file's Read Quality report marks each one. More than that, a
document with no other text, or a table whose digits did not agree (that page was read, and its
numbers are in doubt) refuses the whole document as `low_quality`, with the page numbers in the
failure so the owner knows where to look. Chat keeps no report, so there one failed page always
refuses: a document with holes that nobody can see is never indexed.

An outage (the model server is down) is not a quality verdict: it propagates as a transport
error and the pipeline retries the job. Without an OCR port, or with none of the profile's
routes deployed, the ladder does nothing and the text-layer check refuses a scan exactly as it
did before OCR existed.

The page pictures and the text read from them are pre-mask content (I-6). They live in this
function's locals and are never logged; findings are page numbers, routes, counts and reasons.
"""

from __future__ import annotations

import asyncio
import time
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from utinix.lens.internal.crosscheck import TableCheck, cross_check_tables
from utinix.lens.internal.docir import RUNNING_KINDS, DocBlock, DocKind, blocks_from_docir
from utinix.lens.internal.failures import MAX_FAILED_PAGES, FailureReason, IngestionError
from utinix.lens.internal.intake import IMAGE_MEDIA_TYPES
from utinix.lens.internal.model import Block, PageRoute, ParsedDocument
from utinix.lens.internal.ocr import docir_blocks
from utinix.lens.internal.ocr_quality import (
    KNOWN_LANGUAGES,
    SURE_LINE,
    OcrVerdict,
    has_unsure_lines,
    is_unsure,
    judge_page,
    unreadable_hint_scripts,
)
from utinix.lens.internal.profiles import ProfileSettings
from utinix.lens.internal.quality import BROKEN_HINDI, THIN_LAYER_CHARS, ocr_reasons
from utinix.lens.ports import OcrPage, OcrPort, PageImage, PageRenderPort, PictureReadPort
from utinix.pulse import METRICS

MAX_CONCURRENCY: Final = 16  # also the most pages the renderer takes in one call
DEFAULT_DPI: Final = 200
"""Enough for 8 pt Devanagari; an A4 page is about 1650 x 2340 pixels, under 4 megapixels."""
MIN_CONTENT_CHARS: Final = 20
"""Ink (`_ink`) at which a reading that did not pass is content the page would lose, not
noise. A short line of a real page is past it; specks and stray letters are not."""
DIGIT_MISMATCH: Final = "digit_mismatch"
SCRIPT_NOT_READ: Final = "script_not_read"
"""A page nothing could read, in a deployment configured for a script no engine reads (Santali,
Manipuri). It refuses rather than passing as a blank page: the page may hold that script, and an
owner must see the gap, not a silent hole (ADR 0034)."""

SECOND_OPINION_SECONDS: Final = 20.0
"""What a document's pages may together wait for the vision model when line OCR has already read
them. Chat's 60 s deadline is final, so without a bound a long scan would lose every page."""

_BAD_REPLY: Final = (ValueError, OverflowError, RecursionError)
"""What reading a hostile reply can raise, from the adapter that parses it to the checks that
judge it. `OcrReplyError` is a ValueError. Transport errors and cancellation are not here."""
_NO_BOX: Final = (0.0, 0.0, 0.0, 0.0)


@dataclass(slots=True)
class SecondOpinions:
    """The time one document has left for reading again pages that already have a reading."""

    seconds: float = SECOND_OPINION_SECONDS


@dataclass(frozen=True, slots=True)
class OcrDeps:
    """What the ladder needs. `renderer` None means only image files can be read (a PDF's
    pages cannot be turned into pictures), which is the case in a process with no sandbox."""

    ocr: OcrPort
    renderer: PageRenderPort | None = None
    dpi: int = DEFAULT_DPI
    concurrency: int = 2
    """Pages read at once, and rendered per batch: it bounds both the load on the model server
    and the page pictures held in memory."""
    language_hints: tuple[str, ...] = ()
    """The languages a deployment's documents are written in (``("hi", "en")``). Passed to the
    readers and used by the script check; empty turns that check off."""
    pictures: PictureReadPort | None = None
    """Gives the pictures embedded in a slide deck or a Word file. None leaves them unread."""
    second: SecondOpinions | None = None
    """One document's own, set by whoever reads it (`for_document`)."""

    def __post_init__(self) -> None:
        if not 72 <= self.dpi <= 600 or not 1 <= self.concurrency <= MAX_CONCURRENCY:
            raise ValueError("ocr deps: dpi is 72-600 and concurrency is 1-16")
        if not KNOWN_LANGUAGES.issuperset(self.language_hints):
            # "hindi" for "hi" would leave only Latin expected, and fail every Hindi page.
            raise ValueError("ocr deps: an unknown language code")

    def for_document(self) -> OcrDeps:
        """These, with the time for second opinions one document gets."""
        return replace(self, second=SecondOpinions())


@dataclass(frozen=True, slots=True)
class LadderResult:
    """The document after OCR, and what happened. Numbers and routes only."""

    document: ParsedDocument
    routes: dict[int, PageRoute] = field(default_factory=dict[int, PageRoute])
    scores: dict[int, float] = field(default_factory=dict[int, float])
    escalated: int = 0
    empty_pages: int = 0
    dropped_running: int = 0
    checks: tuple[TableCheck, ...] = ()
    engines: tuple[str, ...] = ()
    unsure: tuple[int, ...] = ()
    """The pages whose reading was kept though the reader was guessing in places."""
    held: tuple[TableCheck, ...] = ()
    """The tables whose digits did not agree, on pages the profile keeps for an owner to decide
    (`hold_on_digit_mismatch`). Not empty means the document must not be published as it is."""
    unread: dict[int, str] = field(default_factory=dict[int, str])
    """The pages left out because no route could read them, each with its failure code
    (`refusal_detail`). Not empty means whoever publishes the document has to say so."""


@dataclass(slots=True)
class PageOutcome:
    page: int
    route: PageRoute | None = None
    blocks: tuple[DocBlock, ...] = ()
    score: float = 0.0
    escalated: bool = False
    empty: bool = False
    failed: str = ""
    engine: str = ""
    checks: tuple[TableCheck, ...] = ()
    held: bool = False
    unsure: bool = False


async def _read(
    deps: OcrDeps, image: PageImage, route: PageRoute
) -> tuple[OcrPage, tuple[DocBlock, ...], OcrVerdict] | None:
    """One route's reading of one page and the gate's verdict on it, or None when the reply
    could not be understood or judged. Transport errors are not caught: an outage is the
    pipeline's to retry. OverflowError is a reply too: a number in it too large to place (a
    box at 1e400) is that route failing. Judging is inside the same guard: a reply the gate
    cannot get through is that route failing as well, not an untyped error for the job."""
    try:
        page = await deps.ocr.read_page(image, route=route, language_hints=deps.language_hints)
        if page.page != image.page:
            return None  # a reply about some other page is not a reading of this one
        blocks = docir_blocks(page, route)
        return page, blocks, judge_page(blocks, language_hints=deps.language_hints)
    except _BAD_REPLY:
        return None  # the error may quote the reply: it is dropped here, never chained (I-1)


async def _read_again(
    deps: OcrDeps, image: PageImage, route: PageRoute
) -> tuple[OcrPage, tuple[DocBlock, ...], OcrVerdict] | None:
    """`_read` for a page that already has a reading: None when the document's time for this is
    up or the reader is down, so the page keeps what it has. After an outage no other page of
    the document waits for that reader."""
    second = deps.second or SecondOpinions()
    if second.seconds > 0:
        started = time.monotonic()
        try:
            async with asyncio.timeout(second.seconds):
                return await _read(deps, image, route)
        except OSError:  # OcrUnavailable and TimeoutError are; cancellation is not
            second.seconds = 0.0
        finally:
            second.seconds -= time.monotonic() - started
    METRICS.lens_quality_finding("second_opinion_missed")
    return None


def _ink_of(text: str) -> int:
    """The characters that are neither whitespace nor punctuation (Unicode P*, which includes
    the underscores of a ruled form)."""
    return sum(
        not char.isspace() and not unicodedata.category(char).startswith("P") for char in text
    )


def _ink(blocks: Sequence[DocBlock]) -> int:
    """How much a reading holds. Running headers and footers are not counted: they are dropped
    from the page anyway."""
    return sum(_ink_of(block.text) for block in blocks if block.kind not in RUNNING_KINDS)


def _sure_ink(page: OcrPage) -> int:
    """How much of a page line OCR was sure of. Its guesses at handwriting are left out."""
    return sum(
        _ink_of(region.content)
        for region in page.regions
        if region.confidence is not None and region.confidence >= SURE_LINE
    )


def _cross_check(
    blocks: Sequence[DocBlock], lite: OcrPage | None, image: PageImage
) -> tuple[TableCheck, ...]:
    """The page's tables compared with line OCR of the same page.

    Without a line reading that can be relied on (`lite` is None) the tables are
    compared with a page of no lines, which reports each one unchecked the way a table with
    no lines in its box is. A comparison that fails on a hostile reply reports the same, with
    no numbers counted. Either way the table is kept and the finding says nobody verified it.
    """
    if lite is None:
        lite = OcrPage(image.page, image.width, image.height, (), engine="")
    try:
        return cross_check_tables(blocks, lite)
    except _BAD_REPLY:
        return tuple(
            TableCheck(block.id, block.page, block.bbox or _NO_BOX, 0, 0, 0, checked=False)
            for block in blocks
            if block.kind is DocKind.TABLE and block.page is not None
        )


def _stop_if_cancelled() -> None:
    """End this page's task if it was cancelled, before it starts another read. A task is
    cancelled once: a reader that swallowed it would otherwise have the next route read in
    full while the batch waits to report an outage."""
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError


async def _line_reading(
    deps: OcrDeps, image: PageImage, seen: dict[PageRoute, OcrPage]
) -> OcrPage | None:
    """Line OCR of the page to compare its tables with, or None when there is none to rely on.

    Line OCR already in `seen` read the page before the vision model did and failed the gate
    (or the page would be its reading), so it is no evidence either way."""
    if PageRoute.OCR_LITE not in deps.ocr.routes or PageRoute.OCR_LITE in seen:
        return None
    _stop_if_cancelled()
    reading = await _read(deps, image, PageRoute.OCR_LITE)
    if reading is None or not reading[2].ok or reading[2].empty:
        return None
    return reading[0]


def refusal_detail(failures: Iterable[str]) -> str:
    """The one detail code for a document a page failed in. The most actionable reason wins when
    pages failed for different reasons: a script no engine reads is a deployment gap, not a bad
    scan, and a digit mismatch is not a generic low-quality page."""
    codes = set(failures)
    if SCRIPT_NOT_READ in codes:
        return SCRIPT_NOT_READ
    if DIGIT_MISMATCH in codes:
        return DIGIT_MISMATCH
    return "ocr_quality"


def _blank_or_refuse(
    outcome: PageOutcome,
    deps: OcrDeps,
    ink: Mapping[PageRoute, int],
    seen: Mapping[PageRoute, OcrPage],
) -> None:
    """A page no route read, with no usable text layer: a blank page, or a typed refusal when
    the deployment is configured for a script no engine reads. Such a page may hold that script,
    so refuse it rather than drop it as blank; a genuinely blank sheet refuses too, since the
    deployment has no reader for its own script and the owner must see that gap (ADR 0034, #611)."""
    if unreadable_hint_scripts(deps.language_hints, deps.ocr.routes):
        outcome.failed = SCRIPT_NOT_READ
    else:
        blank = min(ink, key=ink.__getitem__)  # the emptiest reading; the first on a tie
        outcome.route, outcome.empty, outcome.engine = blank, True, seen[blank].engine


def _why_unread(unread: str, ink: Mapping[PageRoute, int], native_chars: int) -> str:
    """Why a page no reading was taken for failed; empty when it may be a blank page."""
    if unread or not ink:
        return unread or "ocr_bad_reply"
    return "text_layer_not_read" if native_chars >= MIN_CONTENT_CHARS else ""


async def _climb(
    deps: OcrDeps,
    settings: ProfileSettings,
    routes: Sequence[PageRoute],
    image: PageImage,
    native_chars: int,
) -> PageOutcome:
    """Read one page. `native_chars` is what its unusable text layer holds."""
    outcome = PageOutcome(image.page)
    seen: dict[PageRoute, OcrPage] = {}
    ink: dict[PageRoute, int] = {}  # of each reading that was not taken
    unread = ""  # why a reading that holds content did not pass
    small: PageOutcome | None = None  # a reading that passed with almost nothing in it
    unsure: PageOutcome | None = None  # one that passed and was a guess in places
    sure = 0  # the ink on the lines of `unsure` that were no guess
    for attempt, route in enumerate(routes):
        outcome.escalated = attempt > 0
        _stop_if_cancelled()
        read = _read if unsure is None else _read_again
        reading = await read(deps, image, route)
        if reading is None:
            continue
        page, blocks, verdict = reading
        seen[route] = page
        if verdict.ok and not verdict.empty:
            if _ink(blocks) < MIN_CONTENT_CHARS:
                ink[route] = _ink(blocks)
                small = small or replace(
                    outcome,
                    route=route,
                    blocks=blocks,
                    score=verdict.score,
                    engine=page.engine,
                    unsure=is_unsure(page),
                )
                continue
            if unsure is not None and 2 * _ink(blocks) < sure:
                continue  # it left out most of the print line OCR was sure of
            outcome.route, outcome.blocks, outcome.score = route, blocks, verdict.score
            outcome.engine, outcome.unsure = page.engine, is_unsure(page)
            if route is routes[-1] or not has_unsure_lines(r.confidence for r in page.regions):
                break
            unsure, outcome, sure = outcome, PageOutcome(image.page), _sure_ink(page)
            continue
        ink[route] = _ink(blocks)
        if ink[route] >= MIN_CONTENT_CHARS:
            # "Empty" to the gate is no words; marks with no words in them are still content.
            unread = verdict.reason if not verdict.ok else "marks_without_words"
    # With one route, no second reading confirms that a page with a full text layer holds so little.
    # Nor does any where a script goes unread: a page number may be all they know on such a page.
    confirmed = (
        len(routes) > 1 or native_chars < THIN_LAYER_CHARS
    ) and not unreadable_hint_scripts(deps.language_hints, deps.ocr.routes)
    if outcome.route is None:
        outcome = unsure or (small if confirmed else None) or outcome
    if outcome.route is None:
        outcome.failed = _why_unread(unread, ink, native_chars)
        if not outcome.failed:
            _blank_or_refuse(outcome, deps, ink, seen)
        return outcome
    if _wants_cross_check(settings, outcome):
        lite = await _line_reading(deps, image, seen)
        outcome.checks = _cross_check(outcome.blocks, lite, image)
        if any(check.mismatch for check in outcome.checks):
            # Where the profile holds, the page reads well and only its numbers are in doubt:
            # keep the reading and the checks, so an owner can look at the tables and decide.
            outcome.held = settings.hold_on_digit_mismatch
            outcome.failed = "" if outcome.held else DIGIT_MISMATCH
    return outcome


def _wants_cross_check(settings: ProfileSettings, outcome: PageOutcome) -> bool:
    return (
        settings.cross_check_digits
        and outcome.route is PageRoute.OCR_VLM
        and any(block.kind is DocKind.TABLE for block in outcome.blocks)
    )


async def _gather(
    deps: OcrDeps,
    settings: ProfileSettings,
    routes: Mapping[int, Sequence[PageRoute]],
    images: Sequence[PageImage],
    native_chars: dict[int, int],
) -> list[PageOutcome]:
    """Read a batch of pages, each by its own `routes`."""
    tasks = [
        asyncio.ensure_future(
            _climb(deps, settings, routes[image.page], image, native_chars.get(image.page, 0))
        )
        for image in images
    ]
    try:
        return list(await asyncio.gather(*tasks))
    finally:
        for task in tasks:
            task.cancel()  # a no-op once done; stops the rest when one page hit an outage
        # Wait for the cancelled ones to finish: a request still open when this returns would
        # outlive the job. Their results and errors are collected here and dropped; the error
        # that ended the batch is the one already propagating.
        await asyncio.gather(*tasks, return_exceptions=True)


def ocr_routes(settings: ProfileSettings, deps: OcrDeps) -> list[PageRoute]:
    """The profile's OCR routes that are deployed, in the order tried."""
    return [route for route in settings.ocr_ladder if route in deps.ocr.routes]


async def read_images(
    deps: OcrDeps, settings: ProfileSettings, images: Sequence[PageImage]
) -> list[PageOutcome]:
    """Read pictures that are not pages of a document (`internal.pictures`), each by the
    profile's ladder. One outcome per image, in order; its `page` is the image's own number.
    With no route deployed every outcome is a failure, so ask `ocr_routes` first."""
    routes = ocr_routes(settings, deps)
    return await _gather(deps, settings, {i.page: routes for i in images}, images, {})


def _merge(document: ParsedDocument, outcomes: Sequence[PageOutcome]) -> tuple[ParsedDocument, int]:
    read = {o.page: o for o in outcomes if o.route is not None}
    # A block with no page number sorts with the block before it, so it stays where the
    # extractor put it instead of moving to the front of the document. When OCR replaced the
    # page it followed, it ranks after that page's OCR text: it came after the page's text.
    placed: list[tuple[tuple[int, int], Block]] = []
    last = 0
    for block in document.blocks:
        last = block.page if block.page is not None else last
        if block.page not in read:
            placed.append(((last, int(block.page is None and last in read)), block))
    dropped = 0
    for outcome in sorted(read.values(), key=lambda o: o.page):
        blocks, running = blocks_from_docir(outcome.blocks, flat=True)
        dropped += running
        placed.extend(((outcome.page, 0), block) for block in blocks)
    placed.sort(key=lambda item: item[0])  # stable: order within a page is kept
    kept = [block for _, block in placed]
    chars = dict.fromkeys(read, 0)
    for block in kept:
        if block.page in chars:
            chars[block.page] += len(block.text)
    pages = tuple(
        replace(facts, route=route, text_chars=chars[facts.page])
        if (route := read[facts.page].route if facts.page in read else None) is not None
        else facts
        for facts in document.pages
    )
    return replace(document, blocks=tuple(kept), pages=pages), dropped


def _left_out(
    document: ParsedDocument, outcomes: Sequence[PageOutcome], settings: ProfileSettings
) -> dict[int, str]:
    """The failed pages the document can do without, or none when it has to be refused."""
    failed = {o.page: refusal_detail([o.failed]) for o in outcomes if o.failed}
    # The blank backs of a duplex scan are no pages to be missing a share of.
    written = len(document.pages) - sum(o.empty for o in outcomes)
    few = min(MAX_FAILED_PAGES, settings.max_unread_share * written)
    return {} if len(failed) > few or DIGIT_MISMATCH in failed.values() else failed


async def read_pages(
    document: ParsedDocument,
    payload: bytes,
    settings: ProfileSettings,
    deps: OcrDeps | None,
    *,
    image_size: tuple[int, int] | None = None,
) -> LadderResult:
    """Read by OCR every page of `document` that needs it, and return the merged document.

    Raises `IngestionError`: `too_many_pages` when more pages need OCR than the profile reads,
    `low_quality` when more pages than the profile leaves out (`max_unread_share`) could not be
    read well by any route, when no other page holds text, or when a page's table digits did not
    agree, `extraction_failed` when the renderer did not return the pages asked for. Transport
    errors from the OCR port propagate.

    Where the profile holds digit mismatches, such a page is not a failure: it is kept, and its
    tables are returned in `held`.
    """
    if deps is None:
        return LadderResult(document)
    routes = ocr_routes(settings, deps)
    is_image = document.meta.media_type in IMAGE_MEDIA_TYPES
    reasons = ocr_reasons(document)
    hindi_routes = [route for route in routes if route is PageRoute.OCR_VLM]
    page_routes = {
        page: hindi_routes if reason == BROKEN_HINDI else routes for page, reason in reasons.items()
    }
    pages = sorted(page for page in reasons if page_routes[page])
    if not routes or not pages or (deps.renderer is None and not is_image):
        return LadderResult(document)
    if settings.max_ocr_pages is not None and len(pages) > settings.max_ocr_pages:
        raise IngestionError(FailureReason.TOO_MANY_PAGES, "ocr_page_cap_exceeded")
    deps = deps.for_document()

    native_chars = {facts.page: facts.text_chars for facts in document.pages}
    outcomes: list[PageOutcome] = []
    for start in range(0, len(pages), deps.concurrency):
        batch = pages[start : start + deps.concurrency]
        if is_image:
            width, height = image_size or (1, 1)
            images: tuple[PageImage, ...] = (
                PageImage(1, payload, width, height, document.meta.media_type),
            )
        else:
            assert deps.renderer is not None  # noqa: S101 - returned above without one
            images = await asyncio.to_thread(deps.renderer.render, payload, batch, dpi=deps.dpi)
            if sorted(image.page for image in images) != batch:
                # A page left out would stay unread and be indexed as a hole; one added would
                # replace the text of a page that was never asked about.
                raise IngestionError(FailureReason.EXTRACTION_FAILED, "render_page_mismatch")
        outcomes.extend(await _gather(deps, settings, page_routes, images, native_chars))

    failed = sorted(o.page for o in outcomes if o.failed)
    read = [o for o in outcomes if o.route is not None and not o.failed]
    empty = sum(1 for o in read if o.empty)
    METRICS.lens_quality_finding("ocr_page_read", len(read) - empty)
    if empty:
        METRICS.lens_quality_finding("ocr_page_empty", empty)
    unread = _left_out(document, outcomes, settings)
    # A page left out goes through the merge as one with no text: its own layer is dropped, and
    # the text-layer check does not ask for the page again.
    gaps = [PageOutcome(page, route=page_routes[page][0]) for page in unread]
    merged, dropped = _merge(document, [*read, *gaps])
    if failed:
        METRICS.lens_quality_finding("low_ocr_confidence", len(failed))
        if not unread or merged.is_empty():
            detail = refusal_detail(o.failed for o in outcomes if o.failed)
            raise IngestionError(FailureReason.LOW_QUALITY, detail, pages=tuple(failed))
    held = tuple(check for o in read if o.held for check in o.checks if check.mismatch)
    if held:
        METRICS.lens_quality_finding("digit_mismatch_held", len({check.page for check in held}))
    return LadderResult(
        document=merged,
        routes={o.page: o.route for o in read if o.route is not None},
        scores={o.page: o.score for o in read},
        escalated=sum(1 for o in read if o.escalated),
        empty_pages=empty,
        dropped_running=dropped,
        checks=tuple(check for o in read for check in o.checks),
        engines=tuple(dict.fromkeys(o.engine for o in read if o.engine)),
        held=held,
        unsure=tuple(sorted(o.page for o in read if o.unsure)),
        unread=unread,
    )
