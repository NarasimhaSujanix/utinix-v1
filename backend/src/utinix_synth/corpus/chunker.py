"""Split a document into clause chunks for retrieval.

Every chunk starts with the document title, the in-force note (if any) and the heading path, so a
chunk read on its own still says where it comes from. A clause is the text under the deepest
heading; its key is the heading's number ("4.2") or a slug of the heading. A clause longer than
the limit is split at paragraphs, then lines (a split table repeats its header), then sentences;
the parts share the clause key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from utinix_synth.corpus.model import Document

CHUNK_LIMIT = 1200  # characters, prefix included; every chunk is strictly shorter

_HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_NUMBER = re.compile(
    r"^(?:Rule |Clause |Step |Section |Annexure |Schedule |प्रश्न )?"
    r"(Q?\d+(?:\.\d+)*[A-Z]?(?=[.):]?\s)|[A-Z](?:\.\d+)*(?=[.):]\s))"
)
_SENTENCE = re.compile(r"(?<=[.!?।])\s+")
_BLOCK_LINE = re.compile(r"^(\||- |\* |\d+[.)] )")  # table rows and list items keep their line


@dataclass(frozen=True, slots=True)
class Chunk:
    clause_key: str
    heading: str  # heading path, "4. Domestic (LT-D) > 4.2 Fixed charge"
    content: str


@dataclass
class _Section:
    path: tuple[str, ...]
    paragraphs: list[str]


def chunk_document(doc: Document, limit: int = CHUNK_LIMIT) -> list[Chunk]:
    chunks: list[Chunk] = []
    used: dict[str, int] = {}
    for section in _sections(doc.body):
        if not section.paragraphs:
            continue
        key = _unique(_clause_key(section.path), used)
        heading = " > ".join(section.path)
        prefix = "\n".join(p for p in (doc.title, doc.in_force, heading) if p) + "\n"
        budget = limit - len(prefix) - 1
        if budget < 200:
            raise ValueError(f"{doc.ref}: heading too long to chunk under {limit}")
        for part in _pack(section.paragraphs, budget):
            chunks.append(Chunk(key, heading, prefix + part))
    if not chunks:
        raise ValueError(f"{doc.ref}: no text to chunk")
    return chunks


def _sections(body: str) -> list[_Section]:
    sections = [_Section((), [])]
    stack: list[tuple[int, str]] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            sections[-1].paragraphs.append("\n".join(_unwrap(paragraph)))
            paragraph.clear()

    for line in body.splitlines():
        heading = _HEADING.match(line)
        if heading:
            flush()
            level = len(heading.group(1))
            stack = [(lv, t) for lv, t in stack if lv < level] + [(level, heading.group(2))]
            sections.append(_Section(tuple(t for _, t in stack), []))
        elif line.strip():
            paragraph.append(line.rstrip())
        else:
            flush()
    flush()
    return sections


def _unwrap(lines: list[str]) -> list[str]:
    """Join hard-wrapped prose lines; table rows and list items stay one per line."""
    out: list[str] = []
    for line in lines:
        text = line.strip()
        if out and not _BLOCK_LINE.match(text) and not out[-1].startswith("|"):
            out[-1] = f"{out[-1]} {text}"
        else:
            out.append(text)
    return out


def _clause_key(path: tuple[str, ...]) -> str:
    if not path:
        return "preamble"
    match = _NUMBER.match(path[-1] + " ")
    if match:
        return match.group(1)
    slug = re.sub(r"[^\w]+", "-", path[-1].lower()).strip("-")
    return slug[:48] or "section"


def _unique(key: str, used: dict[str, int]) -> str:
    used[key] = used.get(key, 0) + 1
    return key if used[key] == 1 else f"{key}-{used[key]}"


def _pack(paragraphs: list[str], budget: int) -> list[str]:
    pieces = [piece for p in paragraphs for piece in _split(p, budget)]
    parts: list[str] = []
    current = ""
    for piece in pieces:
        candidate = f"{current}\n\n{piece}" if current else piece
        if len(candidate) <= budget:
            current = candidate
        else:
            parts.append(current)
            current = piece
    if current:
        parts.append(current)
    return parts


def _split(paragraph: str, budget: int) -> list[str]:
    if len(paragraph) <= budget:
        return [paragraph]
    lines = paragraph.split("\n")
    if len(lines) > 1:
        is_table = lines[0].startswith("|") and len(lines) > 2
        header = "\n".join(lines[:2]) + "\n" if is_table else ""
        body = lines[2:] if is_table else lines
        out: list[str] = []
        current = ""
        for line in body:
            for piece in _split(line, budget - len(header)):
                candidate = f"{current}\n{piece}" if current else piece
                if len(header) + len(candidate) <= budget:
                    current = candidate
                else:
                    out.append(header + current)
                    current = piece
        if current:
            out.append(header + current)
        return out
    return _split_words(_SENTENCE.split(paragraph), budget)


def _split_words(sentences: list[str], budget: int) -> list[str]:
    out: list[str] = []
    current = ""
    for sentence in sentences:
        words = sentence.split(" ") if len(sentence) > budget else [sentence]
        for word in words:
            candidate = f"{current} {word}" if current else word
            if len(candidate) <= budget:
                current = candidate
            else:
                if current:
                    out.append(current)
                current = word[:budget]
    if current:
        out.append(current)
    return out
