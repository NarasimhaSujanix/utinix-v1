"""Grounding rail: is each sentence of the answer backed by the retrieved sources?

Plan 03 section 10.4: a grounding problem never blocks. It asks for a new answer first; on
the final attempt unsupported sentences are removed, or the answer is flagged low-confidence
when nothing would be left. Numbers (amounts, dates, units) are checked exactly against the
sources, including lakh / crore and Indian digits; other sentences go to the claim verifier.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from utinix.shield.internal.output_rails import PreparedOutput
from utinix.shield.ports import ClaimVerifier, Outcome, RailMode, RailResult

_BREAK = re.compile(r"(?<=[.!?।॥])\s+|\n+")
_ABBREVIATIONS = ("rs.", "no.", "dr.", "mr.", "mrs.", "sec.", "approx.", "e.g.", "i.e.")
_NUMBER = re.compile(
    r"(?<![A-Za-z0-9.])(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)"
    r"(?:\s*(lakhs?|lacs?|crores?|लाख|करोड|লাখ|কোটি))?",
    re.IGNORECASE,
)
_SCALE = {
    "l": 100_000,
    "c": 10_000_000,
    "ल": 100_000,
    "क": 10_000_000,
    "ল": 100_000,
    "ক": 10_000_000,
}


def split_sentences(text: str) -> list[str]:
    """Sentences, split on . ! ? and the danda, keeping abbreviations such as "Rs." whole."""
    out: list[str] = []
    for piece in (p.strip() for p in _BREAK.split(text)):
        if out and out[-1].lower().endswith(_ABBREVIATIONS):
            out[-1] = f"{out[-1]} {piece}"
        elif piece:
            out.append(piece)
    return out


def numbers(text: str) -> set[float]:
    """Numbers in ``text`` as values: "1,20,000", "1.2 lakh" and "১২০০০০" all give 120000."""
    ascii_text = "".join(
        str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text
    )
    values: set[float] = set()
    for match in _NUMBER.finditer(ascii_text):
        value = float(match.group(1).replace(",", ""))
        unit = match.group(2)
        values.add(round(value * (_SCALE[unit[0].lower()] if unit else 1), 2))
    return values


@dataclass(frozen=True, slots=True)
class GroundingRail:
    verifier: ClaimVerifier | None = None
    threshold: float = 0.5
    name: str = "grounding"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedOutput) -> RailResult:
        sources = request.request.sources
        if sources is None:
            return RailResult(self.name, self.version, Outcome.PASS, "no_retrieval")
        if not sources:
            return RailResult(self.name, self.version, Outcome.FLAG, "unverified")
        evidence = [s.text for s in sources if s.current] or [s.text for s in sources]
        known = numbers(" ".join(evidence)) | numbers(request.request.question.value)
        sentences = split_sentences(request.masked.text.value)
        unsupported = [s for s in sentences if not await self._supported(s, evidence, known)]
        if not unsupported:
            return RailResult(self.name, self.version, Outcome.PASS, "supported")
        reason = f"unsupported:{len(unsupported)}/{len(sentences)}"
        if not request.request.final_attempt:
            return RailResult(self.name, self.version, Outcome.RETRY, reason)
        kept = [s for s in sentences if s not in unsupported]
        if not kept:
            return RailResult(self.name, self.version, Outcome.FLAG, "low_confidence")
        text = " ".join(kept)
        return RailResult(self.name, self.version, Outcome.REDACT, f"removed_{reason}", text=text)

    async def _supported(self, sentence: str, evidence: list[str], known: set[float]) -> bool:
        if not numbers(sentence) <= known:
            return False
        if self.verifier is None:
            return True
        return await self.verifier.support(sentence, evidence) >= self.threshold
