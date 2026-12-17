"""In-memory fakes for every Shield port, with production semantics.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from utinix.contracts.text import MaskedText
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.ports import (
    DecisionRecord,
    EntitySpan,
    IdentifierKind,
    LanguageGuess,
    RailUnavailable,
    SafetyLevel,
    SafetyResult,
    TopicJudgement,
)


@dataclass
class FakeMasker:
    """Implements ``Masker`` with the real Tier-0 rules, which are pure and fast.

    It counts calls so a test can assert masking happened, and never keeps the text (I-1).
    """

    calls: int = 0

    def mask(self, text: str) -> MaskedText:
        self.calls += 1
        return mask_text(text).text


@dataclass
class FakeDecisionSink:
    """Implements ``DecisionSink`` in memory. Records hold ids and codes only, like Vault's."""

    records: list[DecisionRecord] = field(default_factory=list[DecisionRecord])

    async def record(self, records: Sequence[DecisionRecord]) -> None:
        self.records.extend(records)


@dataclass
class FakeClock:
    """Implements ``Clock``. Time changes only when a test sets it."""

    at: datetime = datetime(2026, 1, 1, tzinfo=UTC)

    def now(self) -> datetime:
        return self.at


@dataclass
class FakeLanguageIdentifier:
    """Implements ``LanguageIdentifier``: returns the configured guess and counts calls."""

    guess: LanguageGuess = field(default_factory=lambda: LanguageGuess("en", 0.99, "fake"))
    calls: int = 0

    async def identify(self, text: str) -> LanguageGuess:
        self.calls += 1
        return self.guess


@dataclass
class FakeTextScorer:
    """Implements ``TextScorer``: the highest score among rules whose phrase is in the text.

    ``unavailable`` makes it raise ``RailUnavailable`` like a down model server.
    """

    rules: Mapping[str, float] = field(default_factory=dict[str, float])
    unavailable: bool = False
    calls: int = 0

    async def score(self, text: str) -> float:
        self.calls += 1
        if self.unavailable:
            raise RailUnavailable("fake scorer is down")
        lowered = text.lower()
        return max((s for phrase, s in self.rules.items() if phrase in lowered), default=0.0)


@dataclass
class FakeTopicJudge:
    """Implements ``TopicJudge``: the first rule whose phrase is in the question, else unclear.

    It keeps the instructions it was given (admin text, not user text) for assertions.
    """

    rules: Mapping[str, TopicJudgement] = field(default_factory=dict[str, TopicJudgement])
    last_instructions: str = ""

    async def judge(
        self, instructions: str, question: str, topic_ids: Sequence[str]
    ) -> TopicJudgement:
        self.last_instructions = instructions
        lowered = question.lower()
        return next((j for p, j in self.rules.items() if p in lowered), TopicJudgement("unclear"))


@dataclass
class FakeClaimVerifier:
    """Implements ``ClaimVerifier``: 1.0 when a rule phrase is in both the claim and the evidence,
    else ``default``. ``unavailable`` raises ``RailUnavailable``."""

    phrases: tuple[str, ...] = ()
    default: float = 0.0
    unavailable: bool = False

    async def support(self, claim: str, evidence: Sequence[str]) -> float:
        if self.unavailable:
            raise RailUnavailable("fake verifier is down")
        joined = " ".join(evidence).lower()
        hit = any(p in claim.lower() and p in joined for p in self.phrases)
        return 1.0 if hit else self.default


@dataclass
class FakeConversationState:
    """Implements ``ConversationState`` in memory."""

    counts: dict[str, int] = field(default_factory=dict[str, int])

    async def failures(self, conversation_id: str) -> int:
        return self.counts.get(conversation_id, 0)

    async def record(self, conversation_id: str, *, failed: bool) -> None:
        self.counts[conversation_id] = self.counts.get(conversation_id, 0) + 1 if failed else 0


@dataclass
class FakeScanTarget:
    """Implements ``ScanTarget`` over strings held in memory."""

    name: str
    rows: list[str] = field(default_factory=list[str])

    async def chunks(self) -> AsyncIterator[str]:
        for row in self.rows:
            yield row


@dataclass
class FakeEntityDetector:
    """Implements ``EntityDetector``: a span for every place a rule phrase occurs.

    ``seen`` keeps what it was sent (already masked text) so tests can check no identifier
    reached it; ``unavailable`` raises ``RailUnavailable``.
    """

    rules: Mapping[str, IdentifierKind] = field(default_factory=dict[str, IdentifierKind])
    score: float = 0.9
    unavailable: bool = False
    seen: list[str] = field(default_factory=list[str])

    async def detect(self, text: str) -> Sequence[EntitySpan]:
        if self.unavailable:
            raise RailUnavailable("fake entity detector is down")
        self.seen.append(text)
        spans: list[EntitySpan] = []
        for phrase, kind in self.rules.items():
            start = text.find(phrase)
            while start >= 0:
                spans.append(EntitySpan(kind, start, start + len(phrase), self.score))
                start = text.find(phrase, start + 1)
        return spans


@dataclass
class FakeSafetyClassifier:
    """Implements ``SafetyClassifier``: the first rule whose phrase is in the text, else safe.

    ``calls`` keeps the role and question of each call; ``unavailable`` raises
    ``RailUnavailable`` like a down model server.
    """

    rules: Mapping[str, SafetyResult] = field(default_factory=dict[str, SafetyResult])
    unavailable: bool = False
    calls: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])

    async def classify(
        self, text: str, *, role: Literal["prompt", "response"], question: str | None = None
    ) -> SafetyResult:
        if self.unavailable:
            raise RailUnavailable("fake safety model is down")
        self.calls.append((role, question))
        lowered = text.lower()
        hit = next((r for p, r in self.rules.items() if p in lowered), None)
        return hit or SafetyResult(SafetyLevel.SAFE)
