"""DocIR: the one intermediate format every reader is expressed in.

A native parser, line OCR and the vision model disagree about everything (units, reading order,
what a table is). DocIR is where they are made to agree, so that a reader can be swapped or
compared without touching a stage after it. The contract is
`contracts/docir/docir.schema.json`; this module is its Python side, and a contract test holds
the two together.

What DocIR guarantees that `ParsedDocument` alone does not:

- reading order is explicit (`order`), never implied by a list position a merge could disturb;
- a block says which reader produced it and how confident that reader was;
- a page says how it was read (`route`) and how well (`quality_score`);
- a table keeps its cells, so a digit can be checked against a second reader;
- running headers and footers are labelled, not deleted, so dropping them is a decision the
  pipeline makes and counts.

DocIR holds text BEFORE masking (I-6). It is the saved output of the extract stage and nothing
else: it is never returned by an API, never logged, and `text` is kept out of every repr.

The pipeline's working model is still `ParsedDocument`; `blocks_from_docir` is the one way
across. A table becomes one block per rendered row (`header: value | ...`), exactly as the
spreadsheet and Word readers render theirs, so a figure is never stored without its column.
A native document keeps one box per text line and is not passed through DocIR on its way to
the chunker: `docir_from_parsed` (one bounding box per block) is for saving and comparing.
"""

from __future__ import annotations

import math
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import pairwise
from typing import Final, cast

from utinix.lens.internal.boxes import clamp_box
from utinix.lens.internal.extractors.rows import (
    MAX_HEADER_ROWS,
    clean_headers,
    output_limit,
    render_rows,
    stack_headers,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, Box, PageFacts, PageRoute, ParsedDocument
from utinix.lens.internal.wire import INT4_MAX, WireError

DOCIR_VERSION: Final = 1
_FLOAT_MAX: Final = sys.float_info.max
MAX_TABLE_COLUMNS: Final = 512

_SLUG: Final = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_VERSION: Final = re.compile(r"[A-Za-z0-9_.:+-]{0,64}")
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
_MIME: Final = re.compile(r"[a-z0-9][a-z0-9.+-]{0,63}/[a-z0-9][a-z0-9.+-]{0,127}")
_LANGUAGE: Final = re.compile(r"[a-z]{2,3}")
_MAX_LANGUAGES: Final = 8

_DOCUMENT_KEYS: Final = frozenset(
    {
        "v",
        "doc_id",
        "sha256",
        "mime",
        "page_count",
        "language_hints",
        "extractor_runs",
        "pages",
        "blocks",
    }
)
_RUN_KEYS: Final = frozenset({"extractor", "version", "route", "pages"})
_PAGE_KEYS: Final = frozenset({"index", "width", "height", "route", "quality_score"})
_BLOCK_KEYS: Final = frozenset(
    {"id", "page", "order", "kind", "text", "bbox", "confidence", "source_extractor"}
)
_BLOCK_OPTIONAL: Final = frozenset({"path", "table"})
_TABLE_KEYS: Final = frozenset({"rows", "header_rows"})


class DocKind(StrEnum):
    """What a DocIR block is."""

    TITLE = "title"
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    TABLE = "table"
    LIST = "list"
    FIGURE = "figure"
    HEADER = "header"
    FOOTER = "footer"


RUNNING_KINDS: Final = frozenset({DocKind.HEADER, DocKind.FOOTER})
_DOC_KINDS: Final = {kind.value: kind for kind in DocKind}


@dataclass(frozen=True, slots=True)
class DocTable:
    """A table's cells, spans already expanded: every row has the table's width."""

    rows: tuple[tuple[str, ...], ...] = field(repr=False)
    header_rows: int = 1

    def __post_init__(self) -> None:
        widths = {len(row) for row in self.rows}
        if len(widths) > 1 or max(widths, default=0) > MAX_TABLE_COLUMNS:
            raise ValueError("docir table: rows must share one width within the column cap")
        if not 0 <= self.header_rows <= len(self.rows):
            raise ValueError("docir table: header_rows is outside the table")


@dataclass(frozen=True, slots=True)
class DocBlock:
    """One block. `bbox` is (x0, y0, x1, y1) in 0-1 of the displayed page, top-left origin."""

    id: str
    page: int | None
    order: int
    kind: DocKind
    text: str = field(repr=False)
    bbox: tuple[float, float, float, float] | None = None
    confidence: float | None = None
    source_extractor: str = "unknown"
    path: tuple[str, ...] | None = field(default=None, repr=False)
    table: DocTable | None = None

    def __post_init__(self) -> None:
        if not _SLUG.fullmatch(self.id) or not _SLUG.fullmatch(self.source_extractor):
            raise ValueError("docir block: id and source_extractor are slugs")
        if (self.page is not None and self.page < 1) or self.order < 0:
            raise ValueError("docir block: page is 1-based and order is not negative")
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("docir block: confidence is 0-1 or absent")
        if self.bbox is not None:
            x0, y0, x1, y1 = self.bbox
            if not (0.0 <= x0 <= x1 <= 1.0 and 0.0 <= y0 <= y1 <= 1.0):
                raise ValueError("docir block: bbox is 0-1 with x0 <= x1 and y0 <= y1")
        if self.table is not None and self.kind is not DocKind.TABLE:
            raise ValueError("docir block: only a table block carries cells")


@dataclass(frozen=True, slots=True)
class DocPage:
    """One page: its size in the reader's own units (0 when unknown), route and quality."""

    index: int
    width: float = 0.0
    height: float = 0.0
    route: PageRoute = PageRoute.NATIVE
    quality_score: float = 1.0

    def __post_init__(self) -> None:
        sizes = (self.width, self.height)
        if self.index < 1 or not all(math.isfinite(v) and v >= 0 for v in sizes):
            raise ValueError("docir page: index is 1-based and sizes are finite, not negative")
        if not 0.0 <= self.quality_score <= 1.0:
            raise ValueError("docir page: quality_score is 0-1")


@dataclass(frozen=True, slots=True)
class ExtractorRun:
    """One reader's part in a document. `pages` empty means the whole document."""

    extractor: str
    version: str = ""
    route: PageRoute = PageRoute.NATIVE
    pages: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if not _SLUG.fullmatch(self.extractor) or not _VERSION.fullmatch(self.version):
            raise ValueError("docir run: extractor and version are slugs")
        if any(page < 1 for page in self.pages) or len(set(self.pages)) != len(self.pages):
            raise ValueError("docir run: pages are distinct and 1-based")


@dataclass(frozen=True, slots=True)
class DocIR:
    """A whole document in the intermediate format."""

    doc_id: str
    sha256: str
    mime: str
    page_count: int = 0
    language_hints: tuple[str, ...] = ()
    extractor_runs: tuple[ExtractorRun, ...] = ()
    pages: tuple[DocPage, ...] = ()
    blocks: tuple[DocBlock, ...] = ()

    def __post_init__(self) -> None:
        if not _SLUG.fullmatch(self.doc_id) or not _SHA256.fullmatch(self.sha256):
            raise ValueError("docir: doc_id is a slug and sha256 is 64 lowercase hex digits")
        if not _MIME.fullmatch(self.mime) or self.page_count < 0:
            raise ValueError("docir: mime is a media type and page_count is not negative")
        hints = self.language_hints
        if len(hints) > _MAX_LANGUAGES or len(set(hints)) != len(hints):
            raise ValueError("docir: at most eight distinct language hints")
        if not all(_LANGUAGE.fullmatch(hint) for hint in hints):
            raise ValueError("docir: a language hint is a two or three letter code")
        orders = [block.order for block in self.blocks]
        if any(later <= earlier for earlier, later in pairwise(orders)):
            raise ValueError("docir: block order must strictly increase")
        if len({block.id for block in self.blocks}) != len(self.blocks):
            raise ValueError("docir: block ids must be distinct")
        if len({page.index for page in self.pages}) != len(self.pages):
            raise ValueError("docir: page indexes must be distinct")


# --------------------------------------------------------------------------------- to wire


def docir_to_wire(document: DocIR) -> dict[str, object]:
    """Encode as the JSON object the contract describes."""
    return {
        "v": DOCIR_VERSION,
        "doc_id": document.doc_id,
        "sha256": document.sha256,
        "mime": document.mime,
        "page_count": document.page_count,
        "language_hints": list(document.language_hints),
        "extractor_runs": [
            {
                "extractor": run.extractor,
                "version": run.version,
                "route": run.route.value,
                "pages": list(run.pages),
            }
            for run in document.extractor_runs
        ],
        "pages": [
            {
                "index": page.index,
                "width": page.width,
                "height": page.height,
                "route": page.route.value,
                "quality_score": page.quality_score,
            }
            for page in document.pages
        ],
        "blocks": [_block_to_wire(block) for block in document.blocks],
    }


def _block_to_wire(block: DocBlock) -> dict[str, object]:
    wire: dict[str, object] = {
        "id": block.id,
        "page": block.page,
        "order": block.order,
        "kind": block.kind.value,
        "text": block.text,
        "bbox": None if block.bbox is None else list(block.bbox),
        "confidence": block.confidence,
        "source_extractor": block.source_extractor,
    }
    if block.path is not None:
        wire["path"] = list(block.path)
    if block.table is not None:
        wire["table"] = {
            "rows": [list(row) for row in block.table.rows],
            "header_rows": block.table.header_rows,
        }
    return wire


# ------------------------------------------------------------------------------- from wire


def _fail(what: str) -> WireError:
    return WireError(f"docir {what}: wrong shape")  # never echoes content (I-1)


def _mapping(
    obj: object, required: frozenset[str], what: str, optional: frozenset[str] = frozenset()
) -> dict[str, object]:
    if not isinstance(obj, dict):
        raise _fail(what)
    raw = cast("dict[str, object]", obj)
    keys = frozenset(raw)
    if not (required <= keys <= required | optional):
        raise _fail(what)
    return raw


def _list(obj: object, what: str) -> list[object]:
    if not isinstance(obj, list):
        raise _fail(what)
    return cast("list[object]", obj)


def _str(obj: object, what: str, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(obj, str) or (pattern is not None and not pattern.fullmatch(obj)):
        raise _fail(what)
    return obj


def _int(obj: object, what: str, *, minimum: int) -> int:
    if isinstance(obj, bool) or not isinstance(obj, int) or not minimum <= obj <= INT4_MAX:
        raise _fail(what)
    return obj


def _number(obj: object, what: str, *, maximum: float = math.inf) -> float:
    if isinstance(obj, bool) or not isinstance(obj, (int, float)):
        raise _fail(what)
    # Compared before it is converted: JSON allows an integer of any size, and `float()` of
    # one too large raises OverflowError, which is not a WireError. NaN and the infinities
    # fail the same comparison.
    if not 0.0 <= obj <= min(maximum, _FLOAT_MAX):
        raise _fail(what)
    return float(obj)


# An enum member is looked up, never constructed from the wire string: `PageRoute("...")` fails
# with a ValueError that quotes the string, and that error would travel with the WireError as
# its cause or context (I-1).
_ROUTES: Final = {route.value: route for route in PageRoute}


def _route(obj: object, what: str) -> PageRoute:
    route = _ROUTES.get(_str(obj, what))
    if route is None:
        raise _fail(what)
    return route


def _run_from_wire(obj: object) -> ExtractorRun:
    raw = _mapping(obj, _RUN_KEYS, "run")
    return ExtractorRun(
        extractor=_str(raw["extractor"], "run", _SLUG),
        version=_str(raw["version"], "run", _VERSION),
        route=_route(raw["route"], "run"),
        pages=tuple(_int(page, "run", minimum=1) for page in _list(raw["pages"], "run")),
    )


def _page_from_wire(obj: object) -> DocPage:
    raw = _mapping(obj, _PAGE_KEYS, "page")
    return DocPage(
        index=_int(raw["index"], "page", minimum=1),
        width=_number(raw["width"], "page"),
        height=_number(raw["height"], "page"),
        route=_route(raw["route"], "page"),
        quality_score=_number(raw["quality_score"], "page", maximum=1.0),
    )


def _table_from_wire(obj: object) -> DocTable:
    raw = _mapping(obj, _TABLE_KEYS, "table")
    rows = tuple(
        tuple(_str(cell, "table") for cell in _list(row, "table"))
        for row in _list(raw["rows"], "table")
    )
    return DocTable(rows=rows, header_rows=_int(raw["header_rows"], "table", minimum=0))


def _block_from_wire(obj: object) -> DocBlock:
    raw = _mapping(obj, _BLOCK_KEYS, "block", _BLOCK_OPTIONAL)
    kind = _DOC_KINDS.get(_str(raw["kind"], "block"))
    if kind is None:
        raise _fail("block")
    bbox: tuple[float, float, float, float] | None = None
    if raw["bbox"] is not None:
        values = [_number(v, "block", maximum=1.0) for v in _list(raw["bbox"], "block")]
        if len(values) != 4:
            raise _fail("block")
        bbox = (values[0], values[1], values[2], values[3])
    path = raw.get("path")
    table = raw.get("table")
    return DocBlock(
        id=_str(raw["id"], "block", _SLUG),
        page=None if raw["page"] is None else _int(raw["page"], "block", minimum=1),
        order=_int(raw["order"], "block", minimum=0),
        kind=kind,
        text=_str(raw["text"], "block"),
        bbox=bbox,
        confidence=(
            None if raw["confidence"] is None else _number(raw["confidence"], "block", maximum=1.0)
        ),
        source_extractor=_str(raw["source_extractor"], "block", _SLUG),
        path=None if path is None else tuple(_str(p, "block") for p in _list(path, "block")),
        table=None if table is None else _table_from_wire(table),
    )


def docir_from_wire(value: object) -> DocIR:
    """Decode and validate a DocIR object. Raises `WireError`, whose message names the part that
    was wrong and never quotes it."""
    raw = _mapping(value, _DOCUMENT_KEYS, "document")
    if raw["v"] != DOCIR_VERSION or isinstance(raw["v"], bool):
        raise WireError("docir document: unknown version")
    try:
        return DocIR(
            doc_id=_str(raw["doc_id"], "document", _SLUG),
            sha256=_str(raw["sha256"], "document", _SHA256),
            mime=_str(raw["mime"], "document", _MIME),
            page_count=_int(raw["page_count"], "document", minimum=0),
            language_hints=tuple(
                _str(hint, "document", _LANGUAGE)
                for hint in _list(raw["language_hints"], "document")
            ),
            extractor_runs=tuple(
                _run_from_wire(run) for run in _list(raw["extractor_runs"], "document")
            ),
            pages=tuple(_page_from_wire(page) for page in _list(raw["pages"], "document")),
            blocks=tuple(_block_from_wire(block) for block in _list(raw["blocks"], "document")),
        )
    except WireError:
        raise
    except ValueError as error:  # a dataclass invariant: order, widths, ranges
        raise WireError("docir document: invalid values") from error


# ------------------------------------------------------------------------ to working model

_KIND_OUT: Final = {
    DocKind.TITLE: BlockKind.HEADING,
    DocKind.HEADING: BlockKind.HEADING,
    DocKind.PARAGRAPH: BlockKind.PARAGRAPH,
    DocKind.LIST: BlockKind.LIST_ITEM,
    DocKind.FIGURE: BlockKind.CAPTION,
    DocKind.TABLE: BlockKind.TABLE,
}


def _box_of(block: DocBlock) -> tuple[Box, ...]:
    if block.page is None or block.bbox is None:
        return ()
    box = clamp_box(block.page, *block.bbox)
    return () if box is None else (box,)


def _table_input(table: DocTable) -> int:
    """What a table takes to write down, each distinct cell text once and one character per
    cell: the size its rendered text is measured against. A grid repeats a spanned cell in
    every cell it covers, and the sum over all cells can be thousands of times what any
    reader sent."""
    cells = sum(len(row) for row in table.rows)
    distinct = dict.fromkeys(cell for row in table.rows for cell in row)
    return cells + sum(map(len, distinct))


def _header_and_body(table: DocTable) -> tuple[list[str], Sequence[tuple[str, ...]]]:
    """A table's column labels and the rows under them. Header rows that leave no body are
    no header. At most `MAX_HEADER_ROWS` rows are stacked into labels and the rest are body
    rows, as the OCR reader already has it: every header row is repeated on every body row,
    and stacking compares each level of a column with the ones above it."""
    rows = table.rows
    head = min(table.header_rows, MAX_HEADER_ROWS) if table.header_rows < len(rows) else 0
    return (stack_headers(rows[:head]) if head else []), rows[head:]


def _rendered_size(headers: Sequence[str], rows: Sequence[Sequence[str]], limit: int) -> int:
    """How many characters `render_rows` makes of `rows`, counted and never built. The count
    stops once it is past `limit`: by how much does not matter."""
    clean = clean_headers(headers)
    width = len(rows[0]) if rows else 0
    labels = [
        len((clean[index].strip() if index < len(clean) else "") or f"column_{index + 1}")
        for index in range(width)
    ]
    total = 0
    for row in rows:
        pairs = chars = 0
        for label, cell in zip(labels, row, strict=True):
            value = len(cell.strip())
            if value:
                pairs += 1
                chars += label + value
        if pairs:
            total += chars + 5 * pairs - 3  # `: ` inside each pair and ` | ` between two
            if total > limit:
                break
    return total


def table_size(table: DocTable, limit: int) -> int:
    """The length of a table's rendered lines (`table_lines`) added up, with no line built;
    not counted further once it is past `limit`."""
    headers, body = _header_and_body(table)
    size = _rendered_size(headers, body, limit)
    if not size and len(body) < len(table.rows):
        size = _rendered_size([], table.rows, limit)
    return size


def table_lines(table: DocTable, *, limit: int | None = None) -> list[str]:
    """A table's rows as `header: value | ...` lines, like every other tabular reader's.

    A table whose header rows leave no body (or only blank rows) is rendered with no header,
    every row as `column_1: value | ...`: a header-only table would otherwise render nothing
    and its text would be lost without a finding.

    Past `limit` rendered characters the table is refused as a typed TOO_LARGE. Without one
    the limit is what this table alone may render (`output_limit` of what it takes to write
    down); `blocks_from_docir` passes what is left of one limit for a page's tables.
    """
    if limit is None:
        limit = output_limit(_table_input(table))
    headers, body = _header_and_body(table)
    lines = render_rows(headers, body, limit=limit)
    if not lines and len(body) < len(table.rows):
        lines = render_rows([], table.rows, limit=limit)  # the header rows are all the text
    return lines


def _table_budgets(blocks: Sequence[DocBlock]) -> dict[int | None, int]:
    """How many characters the tables of each page may render: `output_limit` of what they
    take to write down together, so one allowance for the page and not one for each table (a
    reply of a thousand small tables, each within its own megabyte, renders a gigabyte). It
    is by page and not by call, so a long document of ordinary tables is not summed.

    Raises TOO_LARGE when a page would render more. The sizes are counted before any line is
    built, so the text that is refused is never held in memory."""
    pages: dict[int | None, list[DocTable]] = {}
    for block in blocks:
        if block.table is not None:
            pages.setdefault(block.page, []).append(block.table)
    limits: dict[int | None, int] = {}
    for page, tables in pages.items():
        left = limits[page] = output_limit(sum(map(_table_input, tables)))
        for table in tables:
            left -= table_size(table, left)
            if left < 0:
                raise IngestionError(FailureReason.TOO_LARGE, "table_output_too_large")
    return limits


def blocks_from_docir(
    blocks: Sequence[DocBlock], *, flat: bool = False
) -> tuple[tuple[Block, ...], int]:
    """DocIR blocks as pipeline blocks, in reading order, and how many running lines were dropped.

    Headers and footers are dropped here and counted. A table with cells becomes one TABLE
    block per rendered row; one without (a native reader's already rendered row), or whose
    cells are all blank, keeps its text. `flat` is for readers that see layout but not
    document structure (OCR): their titles come out as paragraphs and no block gets a path, so
    the structure stage builds the outline from clause numbers, the same way it does for a
    PDF's text layer.

    Raises `IngestionError` (TOO_LARGE, `table_output_too_large`) when the tables of a page
    would together render more text than one page may (`_table_budgets`).
    """
    ordered = sorted(blocks, key=lambda b: b.order)
    left = _table_budgets(ordered)
    out: list[Block] = []
    dropped = 0
    for block in ordered:
        if block.kind in RUNNING_KINDS:
            dropped += 1
            continue
        boxes = _box_of(block)
        lines: list[str] = []
        if block.table is not None:
            lines = table_lines(block.table, limit=left[block.page])
            left[block.page] -= sum(map(len, lines))
        if lines:
            out.extend(Block(BlockKind.TABLE, line, block.page, boxes=boxes) for line in lines)
            continue
        if not block.text.strip():
            continue
        kind = _KIND_OUT[block.kind]
        path = () if flat or block.path is None else block.path
        if kind is BlockKind.HEADING and (flat or not path):
            kind = BlockKind.PARAGRAPH  # a heading with no place in an outline is just a line
        out.append(Block(kind, block.text, block.page, path, boxes))
    return tuple(out), dropped


# ---------------------------------------------------------------------- from working model

_KIND_IN: Final = {
    BlockKind.HEADING: DocKind.HEADING,
    BlockKind.PARAGRAPH: DocKind.PARAGRAPH,
    BlockKind.TABLE: DocKind.TABLE,
    BlockKind.LIST_ITEM: DocKind.LIST,
    BlockKind.CAPTION: DocKind.FIGURE,
}


def _bounding(block: Block) -> tuple[float, float, float, float] | None:
    boxes = [box for box in block.boxes if box.page == block.page]
    if not boxes:
        return None
    return (
        min(b.x0 for b in boxes),
        min(b.y0 for b in boxes),
        max(b.x1 for b in boxes),
        max(b.y1 for b in boxes),
    )


def docir_from_parsed(
    document: ParsedDocument,
    *,
    doc_id: str,
    sha256: str,
    extractor: str,
    scores: dict[int, float] | None = None,
) -> DocIR:
    """A parsed document as DocIR, for saving and comparing.

    `extractor` names the parser; a page the OCR ladder re-read is attributed to its route's
    reader by `PageFacts.route`. A block keeps one box, the bounds of its lines. Language
    hints and reader versions are the caller's to add (`dataclasses.replace`).
    """
    routes = {facts.page: facts.route for facts in document.pages}
    quality = scores or {}

    def source(page: int | None) -> str:
        route = routes.get(page, PageRoute.NATIVE) if page is not None else PageRoute.NATIVE
        return extractor if route is PageRoute.NATIVE else route.value

    blocks = tuple(
        DocBlock(
            id=f"b{order}",
            page=block.page,
            order=order,
            kind=_KIND_IN[block.kind],
            text=block.text,
            bbox=_bounding(block),
            confidence=None,
            source_extractor=source(block.page),
            path=block.path or None,
        )
        for order, block in enumerate(document.blocks)
    )
    by_route: dict[PageRoute, list[int]] = {}
    for facts in document.pages:
        by_route.setdefault(facts.route, []).append(facts.page)
    runs = [ExtractorRun(extractor, "", PageRoute.NATIVE, ())]
    runs.extend(
        ExtractorRun(route.value, "", route, tuple(sorted(pages)))
        for route, pages in sorted(by_route.items())
        if route is not PageRoute.NATIVE
    )
    return DocIR(
        doc_id=doc_id,
        sha256=sha256,
        mime=document.meta.media_type,
        page_count=document.meta.page_count or len(document.pages),
        extractor_runs=tuple(runs),
        pages=tuple(_page_of(facts, quality) for facts in document.pages),
        blocks=blocks,
    )


def _page_of(facts: PageFacts, scores: dict[int, float]) -> DocPage:
    return DocPage(
        index=facts.page,
        route=facts.route,
        quality_score=min(max(scores.get(facts.page, 1.0), 0.0), 1.0),
    )
