"""The normalized document every extractor returns, so downstream code is format-blind.

A PDF, a spreadsheet and an email all arrive here as the same thing: an ordered tuple of
blocks, each knowing its kind, its page and its breadcrumb. Chunking, masking, embedding and
storage are written against this model alone and never against a file format.

`MaskedDocument` is a separate type on purpose. The chunk store accepts only a masked
document, so "did this text go through Shield?" is answered by the type checker rather than
by reading the call site (invariant I-6).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

BLOCK_SEPARATOR = "\n\n"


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
class Block:
    """One structural unit of a document.

    `path` is the breadcrumb from the document root, e.g. ("Tariff Order 2026", "3", "3.2").
    It is what makes a retrieved chunk citable without re-reading the source.
    """

    kind: BlockKind
    text: str
    page: int | None = None
    path: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DocumentMeta:
    """What is known about the document as a whole."""

    title: str
    media_type: str
    page_count: int | None = None
    effective_from: date | None = None
    effective_to: date | None = None


def _join(blocks: tuple[Block, ...]) -> str:
    return BLOCK_SEPARATOR.join(block.text for block in blocks)


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """An extracted document, before masking. Never reaches the chunk store."""

    meta: DocumentMeta
    blocks: tuple[Block, ...] = field(default_factory=tuple)

    def text(self) -> str:
        return _join(self.blocks)

    def is_empty(self) -> bool:
        """True when there is nothing worth indexing.

        A document that parsed without error but holds no non-whitespace text is a failure,
        not a success: indexing it would make the corpus look complete while answering nothing.
        """
        return not any(block.text.strip() for block in self.blocks)


@dataclass(frozen=True, slots=True)
class MaskedDocument:
    """A document whose every block has been through the masking port.

    Only this type may be chunked and stored.
    """

    meta: DocumentMeta
    blocks: tuple[Block, ...] = field(default_factory=tuple)
    redaction_count: int = 0

    def text(self) -> str:
        return _join(self.blocks)
