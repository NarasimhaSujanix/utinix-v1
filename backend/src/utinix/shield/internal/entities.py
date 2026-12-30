"""Apply an entity detector's spans on top of the Tier-0 rules (names with no cue, CH-33).

Spans are checked, not trusted: only names, addresses and emails, inside the text, above the
score threshold, not overlapping each other or an existing mask. If the detector is down, the
rule-masked text is used and the report says it is incomplete.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from types import MappingProxyType

from utinix.contracts.text import MaskedText
from utinix.shield.internal.personal import NAME_TOKEN, name_token
from utinix.shield.internal.public_names import normalise_name
from utinix.shield.ports import EntitySpan, IdentifierKind, MaskReport

_MASKS = {
    IdentifierKind.NAME: "[NAME]",
    IdentifierKind.ADDRESS: "[ADDRESS]",
    IdentifierKind.EMAIL: "[EMAIL]",
}
_EXISTING = re.compile(r"\[[A-Z_ ]+[^\]]*\]|X{4,}[ X]*[0-9A-Z]{0,4}")


def apply_spans(
    report: MaskReport,
    spans: Sequence[EntitySpan],
    threshold: float,
    names: Mapping[str, int] | None = None,
) -> MaskReport:
    """``names`` is the rules' numbered names from the same call (``mask_text(names=...)``), so
    a name the rules already numbered keeps its number when the detector finds it elsewhere."""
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
    numbers = dict(names or {})
    masks = _numbered_names(text, chosen, numbers)
    for span in sorted(chosen, key=lambda s: s.start, reverse=True):
        text = text[: span.start] + masks.get(span, _MASKS[span.kind]) + text[span.end :]
        counts[span.kind] += 1
    text = _by_first_appearance(text, frozenset(numbers.values()))
    return MaskReport(MaskedText(text), MappingProxyType(dict(counts)), report.complete)


def _numbered_names(
    text: str, spans: Sequence[EntitySpan], numbers: dict[str, int]
) -> dict[EntitySpan, str]:
    """Name tokens for the detector's spans: a name the rules numbered keeps its number, a new
    one takes the next free number (added to ``numbers``). Local to this call (#260)."""
    used = [int(n) for n in NAME_TOKEN.findall(text)]
    masks: dict[EntitySpan, str] = {}
    for span in sorted((s for s in spans if s.kind is IdentifierKind.NAME), key=lambda s: s.start):
        key = normalise_name(text[span.start : span.end])
        if key not in numbers:
            numbers[key] = max([*used, *numbers.values()], default=0) + 1
        masks[span] = name_token(numbers[key])
    return masks


def _by_first_appearance(text: str, ours: frozenset[int]) -> str:
    """Renumber this call's name tokens in order of first appearance, so rule and detector
    names read as one sequence. Tokens that were in the text before this call keep theirs."""
    if not ours:
        return text
    base, order = min(ours), dict[int, int]()

    def sub(m: re.Match[str]) -> str:
        number = int(m[1])
        if number not in ours:
            return m[0]
        return name_token(order.setdefault(number, base + len(order)))

    return NAME_TOKEN.sub(sub, text)
