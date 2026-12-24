"""The normalized document every extractor returns, so downstream code is format-blind.

A PDF, a spreadsheet and an email all arrive here as the same thing: an ordered tuple of
blocks, each knowing its kind, its page and its breadcrumb. Chunking, masking, embedding and
storage are written against this model alone and never against a file format.

`MaskedDocument` is a separate type on purpose. The chunk store accepts only a masked
document, so "did this text go through Shield?" is answered by the type checker rather than
by reading the call site (invariant I-6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Final, Literal, get_args

BLOCK_SEPARATOR = "\n\n"
_INTERIOR_SEPARATOR = re.compile(r"\n{2,}")


class PageRoute(StrEnum):
    """How one page's text was read.

    A PDF is routed page by page: a mostly digital file with a few scanned pages keeps its text
    layer where it has one and is read by OCR only where it has none. `OCR_LITE` is line OCR
    (fast, no layout); `OCR_VLM` is the page-level vision model (layout, reading order, tables).
    """

    NATIVE = "native"
    OCR_LITE = "ocr_lite"
    OCR_VLM = "ocr_vlm"


class BlockKind(StrEnum):
    """What a block is, which decides how the chunker may treat it."""

    HEADING = "heading"
    PARAGRAPH = "paragraph"
    TABLE = "table"
    LIST_ITEM = "list_item"
    CAPTION = "caption"


@dataclass(frozen=True, slots=True)
class Span:
    """A half-open character range into a document's joined text."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            msg = f"invalid span: [{self.start}, {self.end})"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class Box:
    """A region of one page, in 0-1 of the displayed page with the origin at the top left.

    Built only by `utinix.lens.internal.boxes`, which clamps and drops degenerate ones; it is
    what lets a citation highlight the quote on the page. Never text, so it is safe to log.
    """

    page: int
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True, slots=True)
class Block:
    """One structural unit of a document.

    `path` is the breadcrumb from the document root, e.g. ("Tariff Order 2026", "3", "3.2").
    It is what makes a retrieved chunk citable without re-reading the source.
    """

    kind: BlockKind
    text: str
    page: int | None = None
    path: tuple[str, ...] = ()
    boxes: tuple[Box, ...] = ()
    """Where the block sits on its page; empty for any extractor that cannot tell (optional)."""


@dataclass(frozen=True, slots=True)
class DocumentMeta:
    """What is known about the document as a whole."""

    title: str
    media_type: str
    page_count: int | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    pipeline_version: str = ""
    """The Lens pipeline that produced this document; empty until the pipeline stamps it."""
    extractors: tuple[str, ...] = ()
    """Every reader that contributed text, in the order used: the parser, then any OCR engine.
    Code identifiers from a closed set, never content. With `pipeline_version` this is what
    lets one collection be re-indexed after a reader changes, without touching the rest."""


@dataclass(frozen=True, slots=True)
class PageFacts:
    """What an extractor measured on one page, so a scanned page can be told from a text page."""

    page: int
    text_chars: int
    image_coverage: float
    # Segments over every vector path on the page: text converted to outlines is drawn as paths,
    # often one compound path, so segments (not path objects) show a page with no text layer.
    path_segments: int = 0
    # Indic text set in a non-Unicode font (Kruti Dev, DevLys, Chanakya): the text layer is
    # Latin gibberish, so the page must be read by OCR.
    legacy_font: bool = False
    # How the page's blocks were read. An extractor always reports NATIVE; the OCR ladder sets
    # the route of each page it re-reads, and the quality checks then judge that page by the
    # text OCR gave it and no longer by the missing text layer.
    route: PageRoute = PageRoute.NATIVE

    def __post_init__(self) -> None:
        if (
            self.page < 1
            or self.text_chars < 0
            or self.path_segments < 0
            or not 0.0 <= self.image_coverage <= 1.0
        ):
            msg = "invalid page facts"
            raise ValueError(msg)


PictureFormat = Literal["png", "jpeg", "other"]
"""What a picture's first bytes say it is. Only ``png`` and ``jpeg`` can be read by OCR."""


@dataclass(frozen=True, slots=True)
class PictureRef:
    """One picture embedded in a slide deck or a Word file, at its first use.

    A reference, not the picture: numbers measured from the package, so that the pipeline can
    decide which pictures are worth reading and ask for exactly those bytes afterwards. It holds
    no name and no text from the file, so it is safe to log (I-1).
    """

    media: int
    """1-based ordinal of the media part among the package's media parts, sorted by member name
    (`media_part_names`). The extractor and the picture reader compute it the same way, so no
    part name crosses the sandbox boundary."""
    after: int
    """How many of the document's blocks come before the picture in reading order."""
    page: int | None = None
    """The slide number in a deck; None in a Word file."""
    width: int = 0
    height: int = 0
    """Pixels, from the image header only (nothing is decoded); 0 when the header gave none."""
    size_bytes: int = 0
    """The part's size as the zip directory declares it: a hint, the reader enforces its cap."""
    format: PictureFormat = "other"
    box: Box | None = None
    """Where the picture sits on its slide; None in a Word file and for a picture that is
    grouped, rotated, flipped or cropped (its shown region is not its frame)."""
    extent: tuple[int, int] | None = None
    """The size it is shown at, in EMU (914,400 to the inch), when the file says."""
    uses: int = 1
    """How many slides of a deck, or places in a Word file, show this media part."""

    def __post_init__(self) -> None:
        sizes = (self.width, self.height, self.size_bytes)
        if (
            self.media < 1
            or self.after < 0
            or self.uses < 1
            or min(sizes) < 0
            or (self.width == 0) != (self.height == 0)
            or (self.page is not None and self.page < 1)
            or self.format not in get_args(PictureFormat)
            or (self.box is not None and self.box.page != self.page)
            or (self.extent is not None and (len(self.extent) != 2 or min(self.extent) < 1))
        ):
            msg = "invalid picture reference"
            raise ValueError(msg)


def _join(blocks: tuple[Block, ...]) -> str:
    return BLOCK_SEPARATOR.join(block.text for block in blocks)


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """An extracted document, before masking. Never reaches the chunk store."""

    meta: DocumentMeta
    blocks: tuple[Block, ...] = field(default_factory=tuple)
    pages: tuple[PageFacts, ...] = ()
    pictures: tuple[PictureRef, ...] = ()
    """Embedded pictures in reading order (PPTX and DOCX); empty for every other extractor."""

    def text(self) -> str:
        return _join(self.blocks)

    def is_empty(self) -> bool:
        """True when there is nothing worth indexing.

        A document that parsed without error but holds no non-whitespace text is a failure,
        not a success: indexing it would make the corpus look complete while answering nothing.
        """
        return not any(block.text.strip() for block in self.blocks)


# Construction token. `MaskedDocument` is structurally identical to `ParsedDocument`, so
# without this any caller could cast an unmasked document into the "masked" type and the
# type checker would wave it through — and the type is re-exported publicly. Requiring a
# module-private token turns that from a review finding into a runtime error.
_MASK_PROVENANCE: Final = object()


@dataclass(frozen=True, slots=True)
class MaskedDocument:
    """A document whose text has been through the masking port.

    Only this type may be chunked and stored. Build it with `as_masked()`; direct
    construction from outside this module raises.
    """

    meta: DocumentMeta
    blocks: tuple[Block, ...] = field(default_factory=tuple)
    redaction_count: int = 0
    provenance: object = None

    def __post_init__(self) -> None:
        if self.provenance is not _MASK_PROVENANCE:
            msg = (
                "MaskedDocument must be built by utinix.lens.internal.model.as_masked, "
                "which only the masking stage calls; a document that did not go through "
                "MaskPort must never be chunked or stored (invariant I-6)"
            )
            raise TypeError(msg)

    def text(self) -> str:
        return _join(self.blocks)


def as_masked(
    *,
    meta: DocumentMeta,
    blocks: tuple[Block, ...],
    redaction_count: int,
) -> MaskedDocument:
    """The only sanctioned way to build a `MaskedDocument`. Call it from the masking stage."""
    return MaskedDocument(
        meta=meta,
        blocks=blocks,
        redaction_count=redaction_count,
        provenance=_MASK_PROVENANCE,
    )


def collapse_block_separators(text: str) -> str:
    """Remove the block separator from inside a block's own text.

    Masking joins blocks and splits the result back, which is only lossless when no block
    contains the separator itself. Extractors that collapse whitespace never produce one; a
    future PDF or OCR handler easily could.
    """
    return _INTERIOR_SEPARATOR.sub("\n", text)
