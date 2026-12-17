"""In-memory fakes for every Shield port, with production semantics.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from utinix.contracts.text import MaskedText
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.ports import DecisionRecord, LanguageGuess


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
