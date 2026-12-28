"""Mask a document's blocks together, keeping each block (#93, I-6).

A number can be split by the document's layout: a PDF line break, one HTML table cell per digit
group. So the blocks are read as one string (joined by a space), the Tier-0 rules find every
identifier in it, and each block then redacts the part of a match it holds. Blocks, their order
and their breadcrumb depth never change; the caller keeps its pages and boxes and pairs them
with the masked blocks by position.

A match inside one block gets its Shield mask (``XXXX XXXX 0124``). A match split over blocks
gets no digit from the original in any piece: each piece is all ``X``. Breadcrumbs are masked
too, because they are shown with every citation. Nothing here keeps an original value or an
inverse: there is no unmask path (I-6). Nothing here logs text (I-1).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from types import MappingProxyType

from utinix.shield.internal.pii_policy import PiiView
from utinix.shield.internal.tier0 import IdentifierSpan, identifier_spans, redact
from utinix.shield.ports import DocumentBlock, DocumentMaskReport, IdentifierKind

_KEEP = 4
_SEGMENT_MAX = 64
_TOKEN = re.compile(r"[\w/#.\-]+")
# Segments that look like numbers but are not identifiers: years and fiscal years ("FY2024",
# "2024-25") and clause numbers ("3.2.1").
_YEAR_OR_CLAUSE = re.compile(
    r"(?:fy|year|yr)?[ _\-]?(?:19|20)\d{2}(?:-\d{2,4})?|(?:\d{1,3}\.)+\d{0,3}", re.IGNORECASE
)
_DATE = re.compile(r"\d{1,4}\s?[-/.]\s?\d{1,2}\s?[-/.]\s?\d{1,4}")
_BAND = re.compile(r"(\d{1,6})-(\d{1,6})")  # a slab band "101-200" used as a key


def identifier_shaped(segment: str) -> bool:
    """A breadcrumb segment that is itself an identifier: one token of 6+ digits, or of letters
    and 4+ digits (``12345678``, ``KA1234567``), and not a year, a date or a clause number.
    Fails closed: no label is needed."""
    text = segment.strip()
    if not text or len(text) > _SEGMENT_MAX or not _TOKEN.fullmatch(text):
        return False
    if _YEAR_OR_CLAUSE.fullmatch(text) or _DATE.fullmatch(text):
        return False
    band = _BAND.fullmatch(text)
    if band and int(band[1]) < int(band[2]):
        return False
    digits = sum(ch.isdigit() for ch in text)
    return digits >= 6 or (any(ch.isalpha() for ch in text) and digits >= 4)


def _x_out(text: str) -> str:
    """``text`` with every letter and digit (any script) replaced by ``X``; separators stay."""
    return "".join("X" if ch.isalnum() else ch for ch in text)


def _segment_mask(segment: str) -> str:
    text = segment.strip()
    tail = text[-_KEEP:]
    if len(text) > _KEEP and tail.isdigit() and tail.isascii():
        return "X" * (len(text) - _KEEP) + tail
    return "X" * len(text)


def _scrub(part: str, view: PiiView) -> str:
    """One breadcrumb segment on its own: identifiers inside it, or the whole segment."""
    if identifier_shaped(part):
        return _segment_mask(part)
    spans = identifier_spans(part, view)
    return redact(part, spans) if spans else part


def _mask_blocks(texts: Sequence[str], spans: Sequence[IdentifierSpan]) -> list[str]:
    """Each block's text with the part of every span it holds redacted. Spans and blocks are
    walked together once (both are sorted), so the cost is linear."""
    out: list[str] = []
    first, start = 0, 0  # the first span that may still touch this or a later block
    for text in texts:
        end = start + len(text)
        while first < len(spans) and spans[first].end <= start:
            first += 1
        pieces: list[IdentifierSpan] = []
        i = first
        while i < len(spans) and spans[i].start < end:
            span = spans[i]
            if span.end > start:
                whole = span.start >= start and span.end <= end
                lo, hi = max(span.start, start), min(span.end, end)
                mask = span.mask if whole else _x_out(text[lo - start : hi - start])
                pieces.append(replace(span, start=lo, end=hi, mask=mask))
            i += 1
        out.append(redact(text, pieces, start) if pieces else text)
        start = end + 1
    return out


def mask_blocks(blocks: Sequence[DocumentBlock], view: PiiView) -> DocumentMaskReport:
    """Mask every identifier in ``blocks`` that ``view`` does not keep, counted by kind."""
    texts = [b.text for b in blocks]
    spans = identifier_spans(" ".join(texts), view)
    masked = _mask_blocks(texts, spans)
    renamed = {b.text: m for b, m in zip(blocks, masked, strict=True) if m != b.text}
    scrubbed: dict[str, str] = {}
    out: list[DocumentBlock] = []
    for block, text in zip(blocks, masked, strict=True):
        path: list[str] = []
        for part in block.path:
            if part not in scrubbed:
                scrubbed[part] = renamed.get(part) or _scrub(part, view)
            path.append(scrubbed[part])
        out.append(DocumentBlock(text, tuple(path)))
    counts: Counter[IdentifierKind] = Counter(span.kind for span in spans)
    return DocumentMaskReport(tuple(out), MappingProxyType(dict(counts)))
