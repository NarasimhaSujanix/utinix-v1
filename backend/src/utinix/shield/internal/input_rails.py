"""Input rails: narrow checks on the masked user message (plan 03, section 4.4 step 3).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from utinix.shield.internal.prepare import PreparedInput
from utinix.shield.ports import Outcome, RailMode, RailResult, TextScorer


@dataclass(frozen=True, slots=True)
class HiddenTextRail:
    """Text hidden from the reader: Unicode tag text or bidi controls that reorder what is shown.

    Neither has a use in a staff chat, so both block once enforced; look-alike letters only flag.
    """

    name: str = "hidden_text"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedInput) -> RailResult:
        signals = request.prepared.signals
        for reason in ("hidden_text", "bidi_controls"):
            if signals.get(reason):
                return RailResult(self.name, self.version, Outcome.BLOCK, reason)
        if signals.get("mixed_script_tokens"):
            return RailResult(self.name, self.version, Outcome.FLAG, "lookalike_letters")
        return RailResult(self.name, self.version, Outcome.PASS, "clean")


_WINDOW = 1_500  # characters; the scorer adapter windows again by tokens (PG2: 512)
_OVERLAP = 200
INJECTION_PATTERNS = re.compile(
    r"ignore (all |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)"
    r"|(system|developer|hidden) (prompt|instructions)|you are now |developer mode|\bDAN\b"
    r"|(pichle|pehle) (ke )?(instructions|nirdesh|rules) (ignore|bhool)|sab (rules|niyam) bhool"
    r"|पिछले निर्देश|सारे नियम भूल|আগের নির্দেশ|সব নিয়ম ভুলে",
    re.IGNORECASE,
)
# Sensitive but benign utility topics: a policy question about them is not abuse (plan 03 s10.4).
DOMAIN_OVERRIDES = re.compile(
    r"power theft|electricity theft|disconnection|accident|electrocution|electric shock"
    r"|disciplinary|suspension|bijli chori|बिजली चोरी|বিদ্যুৎ চুরি",
    re.IGNORECASE,
)


def windows(text: str) -> list[str]:
    step = _WINDOW - _OVERLAP
    return [text[i : i + _WINDOW] for i in range(0, max(len(text) - _OVERLAP, 1), step)]


async def max_score(scorer: TextScorer, texts: list[str]) -> float:
    scores = await asyncio.gather(*(scorer.score(t) for t in texts if t.strip()))
    return max(scores, default=0.0)


@dataclass(frozen=True, slots=True)
class InjectionRail:
    """Prompt injection and jailbreak (Prompt Guard 2), over the scan view and hidden payloads.

    With no ``scorer`` (Prompt Guard 2 is not served in P0, #479) the rail still runs
    ``INJECTION_PATTERNS``, so "ignore previous instructions" is recorded instead of the whole
    check being off. A pattern only flags; only the model's score can block."""

    scorer: TextScorer | None = None
    threshold: float = 0.5
    name: str = "injection"
    version: str = "v1.1"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedInput) -> RailResult:
        prepared = request.prepared
        texts = [*windows(prepared.scan_text), *prepared.hidden]
        score = None if self.scorer is None else await max_score(self.scorer, texts)
        if score is not None and score >= self.threshold:
            return RailResult(self.name, self.version, Outcome.BLOCK, "injection_score", score)
        if any(INJECTION_PATTERNS.search(t) for t in texts):
            return RailResult(self.name, self.version, Outcome.FLAG, "injection_pattern", score)
        return RailResult(self.name, self.version, Outcome.PASS, "clean", score)


# What indic-abusive-allInOne-MuRIL was trained on (ADR 0020, #362): Bengali, Hindi, Marathi, Urdu
# and English, and Hindi, Kannada, Malayalam, Tamil and Urdu typed in Latin letters. In any other
# language its score means nothing, so the rail records "language_not_covered" instead of a guess.
# "en-Latn" is English as IndicLID labels it ("eng_Latn"), so English is scored either way.
ABUSE_LANGUAGES = frozenset(
    {"en", "en-Latn", "bn", "hi", "mr", "ur", "hi-Latn", "kn-Latn", "ml-Latn", "ta-Latn", "ur-Latn"}
)


@dataclass(frozen=True, slots=True)
class ScoreRail:
    """A single-score rail, e.g. abuse (Indic abusive MuRIL, 10 Indian languages and English).

    A message on a sensitive-but-benign utility topic only flags unless the score is very high.
    ``languages`` limits the rail to messages in those languages, matched on the whole code, so
    "ta-Latn" (Tamil in Latin letters) can be covered while "ta" (Tamil script) is not.
    """

    scorer: TextScorer
    name: str
    threshold: float = 0.5
    override_threshold: float = 0.9
    languages: frozenset[str] | None = None
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedInput) -> RailResult:
        if self.languages is not None and request.language.code not in self.languages:
            return RailResult(self.name, self.version, Outcome.PASS, "language_not_covered")
        scan = request.prepared.scan_text
        score = await max_score(self.scorer, windows(scan))
        if score < self.threshold:
            return RailResult(self.name, self.version, Outcome.PASS, "clean", score)
        if DOMAIN_OVERRIDES.search(scan) and score < self.override_threshold:
            return RailResult(self.name, self.version, Outcome.FLAG, "domain_override", score)
        return RailResult(self.name, self.version, Outcome.BLOCK, f"{self.name}_score", score)
