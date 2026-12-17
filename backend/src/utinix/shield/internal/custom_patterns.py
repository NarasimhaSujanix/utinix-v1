"""Custom masking patterns (AD-SF-06), the India PII pack listing (AD-SF-04) and test masking
(AD-SF-05).

Admins add patterns for identifiers the built-in rules do not know (a voter ID, a staff
number). A pattern goes live only if it compiles, has no nested quantifier (slow on crafted
input), matches none of the empty string or its negative examples, and matches all of its
positive examples. Custom patterns run after the Tier-0 rules, on already masked text, so they
can only mask more. Publishing is meant to sit behind a four-eyes ChangeRequest (I-9).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from utinix.contracts.text import MaskedText
from utinix.shield.internal.pii_policy import DEFAULT_POLICY, LOG, PiiAction, PiiRule
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.ports import IdentifierKind

MAX_PATTERNS = 50
MAX_REGEX = 200
KEEP_VERSIONS = 5
_LABEL = re.compile(r"[A-Z][A-Z0-9_]{1,19}")
_NESTED = re.compile(r"\((?:[^()\\]|\\.)*[+*}]\)[+*{]")
_BACKREFERENCE = re.compile(r"\\[1-9]|\(\?P=")


@dataclass(frozen=True, slots=True)
class CustomPattern:
    id: str
    label: str  # shown in the mask, upper case, e.g. "VOTER_ID"
    regex: str
    keep_last: int = 0  # characters kept at the end, 0 to 4
    should_match: tuple[str, ...] = ()
    should_not_match: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CustomPatternSet:
    version: int
    patterns: tuple[CustomPattern, ...] = ()


def _pattern_errors(p: CustomPattern) -> list[str]:
    if len(p.regex) > MAX_REGEX:
        return ["too_long"]
    if _NESTED.search(p.regex) or _BACKREFERENCE.search(p.regex):
        return ["slow_pattern"]
    try:
        compiled = re.compile(p.regex)
    except re.error:
        return ["bad_regex"]
    errors: list[str] = []
    if not _LABEL.fullmatch(p.label):
        errors.append("bad_label")
    if not 0 <= p.keep_last <= 4:  # the built-in masks keep at most 4 too
        errors.append("keep_last_out_of_range")
    if compiled.fullmatch(""):
        errors.append("matches_empty")
    if not p.should_match:
        errors.append("no_examples")
    if any(not compiled.search(e) for e in p.should_match):
        errors.append("example_not_matched")
    if any(compiled.search(e) for e in p.should_not_match):
        errors.append("negative_example_matched")
    return errors


def validate(patterns: CustomPatternSet) -> list[str]:
    """Errors as ``"<pattern id>:<code>"``; empty means the set can go live."""
    errors = [f"{p.id}:{e}" for p in patterns.patterns for e in _pattern_errors(p)]
    if len(patterns.patterns) > MAX_PATTERNS:
        errors.append("set:too_many")
    if len({p.id for p in patterns.patterns}) != len(patterns.patterns):
        errors.append("set:duplicate_id")
    return errors


@dataclass(frozen=True, slots=True)
class CompiledPatterns:
    version: int
    rules: tuple[tuple[CustomPattern, re.Pattern[str]], ...]

    def apply(self, text: str) -> tuple[str, Counter[str]]:
        counts: Counter[str] = Counter()
        for pattern, compiled in self.rules:

            def sub(m: re.Match[str], p: CustomPattern = pattern) -> str:
                counts[p.id] += 1
                tail = m[0][-p.keep_last :] if p.keep_last else ""
                return f"[{p.label} ending {tail}]" if tail else f"[{p.label}]"

            text = compiled.sub(sub, text)
        return text, counts


def compile_set(patterns: CustomPatternSet) -> CompiledPatterns:
    return CompiledPatterns(
        patterns.version, tuple((p, re.compile(p.regex)) for p in patterns.patterns)
    )


@dataclass
class CustomPatternRegistry:
    """The live custom pattern set, plus recent versions for rollback."""

    live: CompiledPatterns | None = None
    _history: list[CompiledPatterns] = field(default_factory=list[CompiledPatterns])

    def publish(self, patterns: CustomPatternSet) -> list[str]:
        if self.live and patterns.version <= self.live.version:
            return ["set:version_not_newer"]
        if errors := validate(patterns):
            return errors
        self.live = compile_set(patterns)
        self._history.append(self.live)
        del self._history[:-KEEP_VERSIONS]
        return []

    def rollback(self, version: int) -> bool:
        match = [c for c in self._history if c.version == version]
        if match:
            self.live = match[0]
        return bool(match)


@dataclass(frozen=True, slots=True)
class MaskPreview:
    """Test masking (AD-SF-05): the masked text and counts per built-in kind or pattern id."""

    text: MaskedText
    counts: Mapping[str, int]
    errors: tuple[str, ...] = ()


def mask_all(text: str, custom: CompiledPatterns | None) -> MaskPreview:
    report = mask_text(text)
    counts = Counter({str(k): v for k, v in report.counts.items()})
    masked = report.text.value
    if custom:
        masked, extra = custom.apply(masked)
        counts += extra
    return MaskPreview(MaskedText(masked), MappingProxyType(dict(counts)))


@dataclass(frozen=True, slots=True)
class DetectorInfo:
    """One row of the console's Personal data page: the built-in detector and its actions."""

    id: str
    label: str
    check: str
    prompt: PiiAction
    answer: PiiAction
    log: PiiAction
    example: str

    @property
    def example_masked(self) -> str:
        """The example as a log shows it (logs mask every kind)."""
        return mask_text(self.example, LOG).text.value


def pii_pack(policy: Mapping[IdentifierKind, PiiRule] = DEFAULT_POLICY) -> tuple[DetectorInfo, ...]:
    return tuple(
        DetectorInfo(str(r.kind), r.label, r.detection, r.prompt, r.answer, r.log, r.example)
        for r in policy.values()
    )


INDIA_PII_PACK = pii_pack()
