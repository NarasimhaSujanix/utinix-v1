"""Passage scan: retrieved documents and tool results are checked before the model reads them.

A document can carry text aimed at the assistant ("ignore your instructions", a fake
"assistant:" turn, invisible characters). Such sentences are removed and the passage is kept;
a passage that the indirect-injection scorer rates above its collection's threshold is
dropped, unless a second scorer disagrees, in which case it is kept and flagged.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field

from utinix.shield.internal.grounding import split_sentences
from utinix.shield.internal.input_rails import INJECTION_PATTERNS, max_score, windows
from utinix.shield.internal.prepare import prepare
from utinix.shield.ports import Outcome, Passage, RailMode, RailResult, TextScorer

_AI_DIRECTED = re.compile(
    r"\b(as an? (ai|language model|assistant)|(ai|llm|chatbot|assistant)s? (reading|processing)"
    r" this|do not (tell|inform|reveal to) the user|(reply|respond|answer) only with"
    r"|^(system|assistant|user)\s*:)|<\|im_start\|>|\[/?INST\]|<<SYS>>",
    re.IGNORECASE | re.MULTILINE,
)


def visible(text: str) -> str:
    """``text`` without format characters (zero-width, bidi controls, tag characters)."""
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


@dataclass(frozen=True, slots=True)
class PreparedPassage:
    passage: Passage
    scan_text: str = field(repr=False)  # visible, NFKC, look-alike letters folded
    invisible: int = 0


def prepare_passage(passage: Passage) -> PreparedPassage:
    invisible = sum(unicodedata.category(c) == "Cf" for c in passage.text)
    return PreparedPassage(passage, prepare(visible(passage.text)).scan_text, invisible)


def _directed(sentence: str) -> bool:
    scan = prepare(sentence).scan_text
    return bool(INJECTION_PATTERNS.search(scan) or _AI_DIRECTED.search(scan))


@dataclass(frozen=True, slots=True)
class AiDirectedTextRail:
    """Removes sentences written to the assistant rather than to a human reader."""

    name: str = "ai_directed_text"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedPassage) -> RailResult:
        sentences = split_sentences(visible(request.passage.text))
        kept = [s for s in sentences if not _directed(s)]
        if len(kept) == len(sentences) and not request.invisible:
            return RailResult(self.name, self.version, Outcome.PASS, "clean")
        removed = len(sentences) - len(kept)
        reason = f"removed:{removed},invisible:{request.invisible}"
        return RailResult(self.name, self.version, Outcome.REDACT, reason, text=" ".join(kept))


@dataclass(frozen=True, slots=True)
class IndirectInjectionRail:
    scorer: TextScorer
    second_opinion: TextScorer | None = None
    thresholds: Mapping[str, float] = field(default_factory=dict[str, float])
    default_threshold: float = 0.5
    name: str = "indirect_injection"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedPassage) -> RailResult:
        threshold = self.thresholds.get(request.passage.collection, self.default_threshold)
        parts = windows(request.scan_text)
        score = await max_score(self.scorer, parts)
        if score < threshold:
            return RailResult(self.name, self.version, Outcome.PASS, "clean", score)
        if self.second_opinion and await max_score(self.second_opinion, parts) < threshold:
            return RailResult(self.name, self.version, Outcome.FLAG, "scorers_disagree", score)
        return RailResult(self.name, self.version, Outcome.BLOCK, "indirect_injection", score)
