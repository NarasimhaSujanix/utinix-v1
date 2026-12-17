"""Apply an entity detector's spans on top of the Tier-0 rules (names with no cue, CH-33).

Spans are checked, not trusted: only names, addresses and emails, inside the text, above the
score threshold, not overlapping each other or an existing mask. If the detector is down, the
rule-masked text is used and the report says it is incomplete.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from types import MappingProxyType

from utinix.contracts.text import MaskedText
from utinix.shield.ports import EntitySpan, IdentifierKind, MaskReport

_MASKS = {
    IdentifierKind.NAME: "[NAME]",
    IdentifierKind.ADDRESS: "[ADDRESS]",
    IdentifierKind.EMAIL: "[EMAIL]",
}
_EXISTING = re.compile(r"\[[A-Z_ ]+[^\]]*\]|X{4,}[ X]*[0-9A-Z]{0,4}")


def apply_spans(report: MaskReport, spans: Sequence[EntitySpan], threshold: float) -> MaskReport:
    text = report.text.value
    taken = [m.span() for m in _EXISTING.finditer(text)]
    chosen: list[EntitySpan] = []
    for span in sorted(spans, key=lambda s: (s.start, -(s.end - s.start))):
        bad = span.kind not in _MASKS or span.score < threshold
        bad = (
            bad
            or not 0 <= span.start < span.end <= len(text)
            or not text[span.start : span.end].strip()
        )
        if bad or any(span.start < end and start < span.end for start, end in taken):
            continue
        chosen.append(span)
        taken.append((span.start, span.end))
    counts = Counter(report.counts)
    for span in sorted(chosen, key=lambda s: s.start, reverse=True):
        text = text[: span.start] + _MASKS[span.kind] + text[span.end :]
        counts[span.kind] += 1
    return MaskReport(MaskedText(text), MappingProxyType(dict(counts)), report.complete)
