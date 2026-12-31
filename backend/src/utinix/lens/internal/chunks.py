"""Turn a masked document into citable chunks.

Each chunk carries a `Span`: the half-open character range `[start, end)` of the masked
document text that the chunk was sliced from, so `document.text()[start:end] == chunk.text`
by construction. The span records *where in the document* the quote came from - the page and
breadcrumb that make a citation locatable (invariant I-4). It does not re-derive the quote:
the quote is `chunk.text`, which is what is stored and what a citation shows; the joined
document text the offsets index into is not itself persisted.

The input is a `MaskedDocument` and never a `ParsedDocument`, which is how the type system
enforces that masking ran first. Masking after chunking would let an identifier split across a
boundary match no pattern in either chunk and reach the store intact.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, replace

from utinix.lens.internal.boxes import merge_boxes
from utinix.lens.internal.model import Block, BlockKind, Box, MaskedDocument, Span

DEFAULT_TARGET_CHARS = 1800
DEFAULT_OVERLAP_CHARS = 200
BLOCK_SEPARATOR_LENGTH = 2  # len("\n\n"), how blocks are joined in MaskedDocument.text()

ROW_PAIR_SEPARATOR = "; "  # how a table row joins its `header: value` pairs

# The shapes Shield leaves behind (`XXXX XXXX 0124`, `XXXXXX0124`, `XXXXX1234X`, `AAAAAXXXXXX`,
# `MAKE-XXXX0124`, `[NAME]`, `[EMAIL]`, `[label ending 0124]`). Lens must not import Shield, so
# the shapes are matched here; a cut or an overlap edge inside one would leave half a mask in a
# chunk that retrieval then quotes. Deliberately a little broad: an extra match only moves a cut.
_MASK_SHAPE = re.compile(
    r"\[[A-Za-z_ ]{1,30}(?: ending \w{1,8})?\]"
    r"|X{4} X{4} \d{4}"
    r"|(?:[A-Za-z]{2,6}-|[A-Z]{4}0)?X{4,32}[A-Za-z0-9]{0,6}"
)

CRUMB_SEPARATOR = " \u203a "  # joins the levels of an embedding header
MAX_HEADER_LEVELS = 5  # the title and the four most specific breadcrumb levels
MAX_HEADER_CHARS = 400  # keeps title + breadcrumb well inside the embedder's input limit

# Checked longest-first so "? " is not mistaken for a bare newline boundary.
_SENTENCE_ENDINGS = (". ", "! ", "? ", ".\n", "\n")


@dataclass(frozen=True, slots=True)
class Chunk:
    """One unit of retrieval, carrying everything a citation needs."""

    ordinal: int
    text: str
    breadcrumb: tuple[str, ...]
    page: int | None
    span: Span
    boxes: tuple[Box, ...] = ()
    """Where the chunk sits on its pages, per page and in reading order; empty when unknown."""
    flags: tuple[str, ...] | None = None
    """Injection flag slugs from `screen_chunks`; None until screened. Never matched text (I-1)."""

    @property
    def summarizable(self) -> bool:
        """Only a screened chunk with no flags may reach a summarizer; unknown fails closed."""
        return self.flags == ()

    def embed_text(self, title: str = "") -> str:
        """What is embedded: a `title \u203a section` header, then the chunk text.

        Only the embedding input carries the header. `text` stays the raw document slice, which
        is what is stored and what a citation quotes (invariant I-4). The title appears once even
        when it is also the first breadcrumb level; of a deep breadcrumb the title and the four
        most specific levels are kept, and the header is capped so it cannot crowd out the body.
        The title and breadcrumb are the masked ones (invariant I-6).
        """
        levels: list[str] = []
        for raw in (title, *self.breadcrumb):
            level = " ".join(raw.split())
            if level and level not in levels:
                levels.append(level)
        if len(levels) > MAX_HEADER_LEVELS:
            levels = [levels[0], *levels[-(MAX_HEADER_LEVELS - 1) :]]
        header = CRUMB_SEPARATOR.join(levels)
        if len(header) > MAX_HEADER_CHARS:
            header = header[: MAX_HEADER_CHARS - 1].rstrip() + "\u2026"
        return f"{header}\n\n{self.text}" if header else self.text


@dataclass(frozen=True, slots=True)
class _Region:
    """A character range of the document plus the provenance of the block it came from."""

    start: int
    end: int
    breadcrumb: tuple[str, ...]
    page: int | None


@dataclass(frozen=True, slots=True)
class _Placed:
    """A block with its absolute offsets into the joined document text."""

    block: Block
    start: int
    end: int


def _place(document: MaskedDocument) -> list[_Placed]:
    """Give every non-empty block its absolute offsets into `document.text()`."""
    placed: list[_Placed] = []
    offset = 0
    for index, block in enumerate(document.blocks):
        if index:
            offset += BLOCK_SEPARATOR_LENGTH
        if block.text.strip():
            placed.append(_Placed(block=block, start=offset, end=offset + len(block.text)))
        offset += len(block.text)
    return placed


def _clear_of_masks(
    position: int, cursor: int, masks: list[tuple[int, int]], starts: list[int]
) -> int:
    """Move a cut out of the middle of a mask so the mask stays whole in the next piece.

    Backs up to the mask's start (so the piece never outgrows the target); only when that would
    leave an empty piece does it move on to the mask's end.
    """
    index = bisect_right(starts, position) - 1
    if index >= 0 and masks[index][0] < position < masks[index][1]:
        return masks[index][0] if masks[index][0] > cursor else masks[index][1]
    return position


def _mask_start(position: int, masks: list[tuple[int, int]], starts: list[int]) -> int:
    """Move an overlap edge back to the start of the mask it falls inside, if any."""
    index = bisect_right(starts, position) - 1
    if index >= 0 and masks[index][0] < position < masks[index][1]:
        return masks[index][0]
    return position


def _split_long(placed: _Placed, target_chars: int, overlap_chars: int) -> list[_Region]:
    """Split one oversized block on sentence boundaries, extending each piece back by overlap.

    Neither a cut nor an overlap edge lands inside a Shield mask.
    """
    text = placed.block.text
    masks = [match.span() for match in _MASK_SHAPE.finditer(text)]
    starts = [start for start, _ in masks]
    regions: list[_Region] = []
    cursor = 0
    while cursor < len(text):
        limit = min(cursor + target_chars, len(text))
        cut = limit
        if limit < len(text):
            # Only boundaries actually found count: rfind returns -1 when absent, and adding
            # len(ending) to that would fabricate a cut a character or two into the chunk.
            found = [
                position + len(ending)
                for ending in _SENTENCE_ENDINGS
                if (position := text.rfind(ending, cursor, limit)) != -1
            ]
            if found and max(found) > cursor:
                cut = max(found)
            elif (space := text.rfind(" ", cursor, limit)) > cursor:
                # No sentence end: break after a space so words stay whole where one exists.
                cut = space + 1
        cut = min(_clear_of_masks(cut, cursor, masks, starts), len(text))
        start = (
            cursor if not regions else _mask_start(max(0, cursor - overlap_chars), masks, starts)
        )
        regions.append(
            _Region(
                start=placed.start + start,
                end=placed.start + cut,
                breadcrumb=placed.block.path,
                page=placed.block.page,
            )
        )
        cursor = cut
    return regions


def _row_atoms(text: str, target_chars: int) -> list[tuple[int, int]]:
    """The indivisible pieces of a row: each `header: value` pair, or, for a pair that alone
    exceeds the target, its space-bounded cuts (hard cuts where there is no space)."""
    atoms: list[tuple[int, int]] = []
    pair_start = 0
    while pair_start <= len(text):
        found = text.find(ROW_PAIR_SEPARATOR, pair_start)
        pair_end = len(text) if found == -1 else found
        cursor = pair_start
        while cursor < pair_end:
            limit = min(cursor + target_chars, pair_end)
            cut = limit
            if limit < pair_end and (space := text.rfind(" ", cursor, limit)) > cursor:
                cut = space + 1
            atoms.append((cursor, cut))
            cursor = cut
        if found == -1:
            break
        pair_start = found + len(ROW_PAIR_SEPARATOR)
    return atoms


def _split_row(placed: _Placed, target_chars: int) -> list[_Region]:
    """Split one over-long table row between its `header: value` pairs, never inside one.

    Only a single pair longer than the target is cut, at spaces and without overlap, so no
    chunk exceeds the size bound (and the embedding input limit behind it).
    """
    text = placed.block.text
    regions: list[_Region] = []
    piece_start, piece_end = 0, 0
    for start, end in _row_atoms(text, target_chars):
        if end - piece_start > target_chars and piece_end > piece_start:
            regions.append(_row_region(placed, piece_start, piece_end))
            piece_start = start
        piece_end = end
    regions.append(_row_region(placed, piece_start, piece_end))
    return regions


def _row_region(placed: _Placed, start: int, end: int) -> _Region:
    return _Region(
        start=placed.start + start,
        end=placed.start + end,
        breadcrumb=placed.block.path,
        page=placed.block.page,
    )


def _ancestor_run_start(held: list[_Placed], path: tuple[str, ...]) -> int:
    """Index where the run of held headings that all sit above `path` begins."""
    start = len(held)
    while start and path[: len(held[start - 1].block.path)] == held[start - 1].block.path:
        start -= 1
    return start


def _first_body_page(items: list[_Placed]) -> int | None:
    """The page a joined region is cited to: where its text starts, not its carried headings."""
    body = (i.block.page for i in items if i.block.kind is not BlockKind.HEADING)
    return next(body, items[-1].block.page)


def _sides(placed: list[_Placed], unread: frozenset[int]) -> list[list[_Placed]]:
    """`placed` cut wherever a page in `unread` lies between two blocks. Text after the cut loses
    the part and clause names it only carries over from before it: the next ones may start on the
    missing page, and a citation must not name the wrong one (I-4)."""
    sides: list[list[_Placed]] = [[]]
    before: int | None = None
    last: tuple[str, ...] = ()  # the path of the block before
    stale: tuple[str, ...] = ()  # the names carried over
    for item in placed:
        path, page = item.block.path, item.block.page
        if page is not None:
            if before is not None and any(before < missing < page for missing in unread):
                stale = last
                sides.append([])
            before = page
        last = path
        if item.block.kind is BlockKind.HEADING and path == stale[: len(path)]:
            stale = path[:-1]  # the heading itself says this name again
        shared = 0
        while shared < min(len(path), len(stale)) and path[shared] == stale[shared]:
            shared += 1
        stale = stale[:shared]  # a name that changed was said after the cut, and all below it
        sides[-1].append(
            replace(item, block=replace(item.block, path=path[shared:])) if shared else item
        )
    return sides


def _regions(
    placed: list[_Placed], target_chars: int, overlap_chars: int, *, join_pages: bool = False
) -> list[_Region]:
    """Group placed blocks into chunk-sized regions.

    With `join_pages`, prose of one clause (the same non-empty breadcrumb) is kept together
    across a page break: a clause that starts at the foot of page 4 and ends on page 5 is one
    chunk, cited to the page it starts on, with boxes on both. Table rows and text with no
    breadcrumb stay page-bounded: a page number is the only place they have.

    Table rows pack with other table rows (same breadcrumb and page) up to the target, never
    with prose (only with the heading right above them), and are never overlapped: a repeated
    row would be retrieved and cited twice. A row longer than the target is split between its
    pairs. Overlap only ever applies inside `_split_long`, to prose.

    A heading joins the first text or table under it, also when that text is a numbered
    sub-clause with its own breadcrumb. A heading with no body is held back. If the next heading
    sits under it (it is that section's parent), it is carried into the child's first chunk. If
    the next heading is a sibling or an unrelated section, the held heading is its own small
    chunk, never dropped and never presented as the next section's text. Headings still held at
    the end of the document join the last prose chunk when they fit, else stand alone.
    """
    regions: list[_Region] = []
    pending: list[_Placed] = []
    held: list[_Placed] = []

    def region_of(items: list[_Placed]) -> _Region:
        return _Region(
            start=items[0].start,
            end=items[-1].end,
            breadcrumb=items[-1].block.path,
            page=_first_body_page(items) if join_pages else items[-1].block.page,
        )

    def flush() -> None:
        if not pending:
            return
        regions.append(region_of(pending))
        pending.clear()

    def release_held() -> None:
        """Held headings that nothing absorbed each become their own chunk."""
        flush()
        regions.extend(region_of([heading]) for heading in held)
        held.clear()

    for index, item in enumerate(placed):
        is_table = item.block.kind is BlockKind.TABLE
        is_heading = item.block.kind is BlockKind.HEADING
        short = len(item.block.text) <= target_chars

        if is_heading and short:
            # Only trailing headings that are all ancestors of this one are carried; anything
            # before them is a sibling or unrelated section and stands alone.
            carried = _ancestor_run_start(held, item.block.path)
            ancestors = held[carried:]
            del held[carried:]
            release_held()
            nxt = placed[index + 1] if index + 1 < len(placed) else None
            if nxt is None or (nxt.block.kind is BlockKind.HEADING):
                held.extend([*ancestors, item])
                continue
            flush()
            pending.extend([*ancestors, item])
            continue

        if held:
            release_held()

        if is_table and len(item.block.text) > target_chars:
            flush()
            regions.extend(_split_row(item, target_chars))
            continue

        if not is_table and len(item.block.text) > target_chars:
            flush()
            regions.extend(_split_long(item, target_chars, overlap_chars))
            continue

        tail = pending[-1] if pending else None
        same_clause = join_pages and not is_table and bool(item.block.path)
        # A pending heading has no body yet, so it takes whatever sits under it: "3. Supersession"
        # takes "3.1 ...", whose breadcrumb is one level deeper, or the section's table.
        headed = (
            tail is not None
            and tail.block.kind is BlockKind.HEADING
            and item.block.path[: len(tail.block.path)] == tail.block.path
        )
        incompatible = tail is not None and (
            ((tail.block.kind is BlockKind.TABLE) != is_table and not headed)
            or (tail.block.path != item.block.path and not headed)
            or (tail.block.page != item.block.page and not same_clause)
        )
        too_long = pending and (item.end - pending[0].start) > target_chars
        if incompatible or too_long:
            flush()
        pending.append(item)

    flush()
    if held:
        _settle_trailing(regions, held, placed, target_chars)
    return regions


def _settle_trailing(
    regions: list[_Region], held: list[_Placed], placed: list[_Placed], target_chars: int
) -> None:
    """Headings with no body anywhere after them: join the last prose chunk if they fit."""
    first, last = held[0], held[-1]
    previous = regions[-1] if regions else None
    prose_ends = {item.end for item in placed if item.block.kind is not BlockKind.TABLE}
    if (
        previous is not None
        and previous.end in prose_ends
        and last.end - previous.start <= target_chars
        and first.start - previous.end == BLOCK_SEPARATOR_LENGTH
    ):
        regions[-1] = replace(previous, end=last.end)
        return
    regions.append(
        _Region(start=first.start, end=last.end, breadcrumb=last.block.path, page=last.block.page)
    )


def _region_boxes(placed: list[_Placed], ends: list[int], region: _Region) -> tuple[Box, ...]:
    """The boxes of every block the region's span covers, in reading order, capped."""
    first = bisect_right(ends, region.start)  # the first block that ends after the region starts
    covered: list[Box] = []
    for item in placed[first:]:
        if item.start >= region.end:
            break
        covered.extend(item.block.boxes)
    return merge_boxes(covered)


def chunk_document(
    document: MaskedDocument,
    *,
    target_chars: int = DEFAULT_TARGET_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
    join_pages: bool = False,
    unread: frozenset[int] = frozenset(),
) -> tuple[Chunk, ...]:
    """Chunk an already-masked document, preserving structure and exact provenance.

    `join_pages` keeps a clause together across a page break (the Knowledge profile); without
    it every chunk sits on one page (the Chat profile, and the behaviour before profiles).

    `unread` is the pages whose text is missing. No chunk runs from one side of such a page to
    the other: joined, the two would read as one sentence.
    """
    if target_chars < 1:
        msg = f"target_chars must be at least 1, got {target_chars}"
        raise ValueError(msg)
    if overlap_chars < 0:
        msg = f"overlap_chars must not be negative, got {overlap_chars}"
        raise ValueError(msg)
    # A non-positive target made `_split_long` advance its cursor by zero and loop forever on
    # any oversized block; guard the input rather than the loop so the fault is a clear error
    # at the call site, not a hang in a worker.
    text = document.text()
    placed = _place(document)
    regions = [
        region
        for side in _sides(placed, unread)
        for region in _regions(side, target_chars, overlap_chars, join_pages=join_pages)
    ]
    ends = [item.end for item in placed]
    chunks = [
        Chunk(
            ordinal=ordinal,
            text=text[region.start : region.end],
            breadcrumb=region.breadcrumb,
            page=region.page,
            span=Span(start=region.start, end=region.end),
            boxes=_region_boxes(placed, ends, region),
        )
        for ordinal, region in enumerate(regions)
    ]
    # A region that is only whitespace (an overlap window that reached back across a block
    # separator into blank space) carries nothing to retrieve and would embed as noise; its
    # ordinal would also leave a gap. Drop it and renumber so ordinals stay contiguous.
    kept = [chunk for chunk in chunks if chunk.text.strip()]
    return tuple(replace(chunk, ordinal=ordinal) for ordinal, chunk in enumerate(kept))
