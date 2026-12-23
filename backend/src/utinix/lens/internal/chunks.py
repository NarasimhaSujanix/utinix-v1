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

from dataclasses import dataclass, replace

from utinix.lens.internal.model import Block, BlockKind, MaskedDocument, Span

DEFAULT_TARGET_CHARS = 1800
DEFAULT_OVERLAP_CHARS = 200
BLOCK_SEPARATOR_LENGTH = 2  # len("\n\n"), how blocks are joined in MaskedDocument.text()

ROW_PAIR_SEPARATOR = "; "  # how a table row joins its `header: value` pairs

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


def _split_long(placed: _Placed, target_chars: int, overlap_chars: int) -> list[_Region]:
    """Split one oversized block on sentence boundaries, extending each piece back by overlap."""
    text = placed.block.text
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
        start = cursor if not regions else max(0, cursor - overlap_chars)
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


def _split_row(placed: _Placed, target_chars: int) -> list[_Region]:
    """Split one over-long table row between its `header: value` pairs, never inside one.

    A single pair longer than the target stays whole: cutting inside it would separate a value
    from its header, which is the thing that makes a retrieved row meaningful.
    """
    text = placed.block.text
    regions: list[_Region] = []
    piece_start = 0
    pair_start = 0
    while pair_start < len(text):
        found = text.find(ROW_PAIR_SEPARATOR, pair_start)
        pair_end = len(text) if found == -1 else found
        if pair_end - piece_start > target_chars and pair_start > piece_start:
            regions.append(_row_region(placed, piece_start, pair_start - len(ROW_PAIR_SEPARATOR)))
            piece_start = pair_start
        pair_start = len(text) if found == -1 else found + len(ROW_PAIR_SEPARATOR)
    regions.append(_row_region(placed, piece_start, len(text)))
    return regions


def _row_region(placed: _Placed, start: int, end: int) -> _Region:
    return _Region(
        start=placed.start + start,
        end=placed.start + end,
        breadcrumb=placed.block.path,
        page=placed.block.page,
    )


def _regions(placed: list[_Placed], target_chars: int, overlap_chars: int) -> list[_Region]:
    """Group placed blocks into chunk-sized regions.

    Table rows pack with other table rows (same breadcrumb and page) up to the target, never
    with prose, and are never overlapped: a repeated row would be retrieved and cited twice. A
    row longer than the target is split between its pairs. Overlap only ever applies inside
    `_split_long`, to prose.
    """
    regions: list[_Region] = []
    pending: list[_Placed] = []

    def flush() -> None:
        if not pending:
            return
        regions.append(
            _Region(
                start=pending[0].start,
                end=pending[-1].end,
                breadcrumb=pending[0].block.path,
                page=pending[0].block.page,
            )
        )
        pending.clear()

    for item in placed:
        is_table = item.block.kind is BlockKind.TABLE
        if is_table and len(item.block.text) > target_chars:
            flush()
            regions.extend(_split_row(item, target_chars))
            continue

        if not is_table and len(item.block.text) > target_chars:
            flush()
            regions.extend(_split_long(item, target_chars, overlap_chars))
            continue

        incompatible = pending and (
            (pending[0].block.kind is BlockKind.TABLE) != is_table
            or pending[0].block.path != item.block.path
            or pending[0].block.page != item.block.page
        )
        too_long = pending and (item.end - pending[0].start) > target_chars
        if incompatible or too_long:
            flush()
        pending.append(item)

    flush()
    return regions


def chunk_document(
    document: MaskedDocument,
    *,
    target_chars: int = DEFAULT_TARGET_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> tuple[Chunk, ...]:
    """Chunk an already-masked document, preserving structure and exact provenance."""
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
    regions = _regions(_place(document), target_chars, overlap_chars)
    chunks = [
        Chunk(
            ordinal=ordinal,
            text=text[region.start : region.end],
            breadcrumb=region.breadcrumb,
            page=region.page,
            span=Span(start=region.start, end=region.end),
        )
        for ordinal, region in enumerate(regions)
    ]
    # A region that is only whitespace (an overlap window that reached back across a block
    # separator into blank space) carries nothing to retrieve and would embed as noise; its
    # ordinal would also leave a gap. Drop it and renumber so ordinals stay contiguous.
    kept = [chunk for chunk in chunks if chunk.text.strip()]
    return tuple(replace(chunk, ordinal=ordinal) for ordinal, chunk in enumerate(kept))
