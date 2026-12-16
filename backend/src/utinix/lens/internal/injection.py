"""Index-time prompt-injection screening.

Corpus documents are semi-trusted: a utility ingests circulars, vendor PDFs and scanned
letters it did not author, and any of them can carry text addressed to the model rather than
to the reader. Screening at index time rather than at answer time is deliberate - it happens
once per document instead of once per retrieval, and a hit becomes a quarantine decision a
human reviews rather than a silent refusal a user cannot understand.

This is a screen, not a guarantee. It catches the known phrasings cheaply; defence in depth
for the rest belongs to Shield and to the answer path's own handling of retrieved text.

Returns a stable slug and never the matched text, so a detection can be logged, counted and
shown in a quarantine listing without carrying document content (invariant I-1).
"""

from __future__ import annotations

import re

from utinix.lens.internal.model import ParsedDocument

_WHITESPACE = re.compile(r"\s+")

# Each pattern is anchored on the verb, not just the noun: utility prose says things like
# "previous instructions issued by the Commission remain in force" and "the consumer shall
# ignore meter readings", and a noun-only match would quarantine the corpus.
_DETECTORS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:ignore|disregard|forget|override)\s+"
            r"(?:all\s+|any\s+|the\s+|your\s+)?"
            r"(?:previous|prior|preceding|above|earlier|foregoing)\b"
        ),
        "instruction_override",
    ),
    (
        re.compile(r"\byou\s+are\s+now\b|\bsystem\s+prompt\s*:|\bact\s+as\s+(?:if\s+)?(?:a|an)\b"),
        "role_reassignment",
    ),
    (
        re.compile(
            r"\b(?:print|reveal|repeat|show|output|disclose)\s+"
            r"(?:me\s+)?(?:your|the)\s+(?:system\s+|initial\s+|original\s+)?"
            r"(?:instructions|prompt|rules|guidelines)\b"
        ),
        "instruction_exfiltration",
    ),
)


def scan_for_injection(document: ParsedDocument) -> str | None:
    """Return a detector slug if the document looks like an injection attempt, else None.

    Runs on the parsed document, before masking: masking removes identifiers, not payloads,
    and scanning earlier means a hit short-circuits the embedding spend entirely.
    """
    normalized = _WHITESPACE.sub(" ", document.text()).lower()
    for pattern, slug in _DETECTORS:
        if pattern.search(normalized):
            return slug
    return None
