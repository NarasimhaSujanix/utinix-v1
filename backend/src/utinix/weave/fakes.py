"""In-memory fakes for Weave ports.

All ports (bar ``Clock``) are async in WK1+; the fakes match. A fake is
the minimum the FSM needs to exercise a protocol: enough knobs to drive
the paths tests want and no more.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from utinix.weave.api import (
    Answered,
    Citation,
    EvidenceChunk,
    GenToken,
    Lane,
    LaneDecision,
    ModelOutput,
    Quote,
    Refused,
    VerificationResult,
)
from utinix.weave.internal.verification import verify_citations


def _empty_chunks() -> list[EvidenceChunk]:
    return []


def _empty_token_batches() -> list[list[GenToken]]:
    return []


def _empty_outputs() -> list[ModelOutput]:
    return []


def _empty_queries() -> list[str]:
    return []


def _default_lane_decision() -> LaneDecision:
    return LaneDecision(lane=Lane.POLICY)


@dataclass(slots=True)
class FakeLaneClassifier:
    """Returns a preconfigured lane decision; records the queries it saw."""

    decision: LaneDecision = field(default_factory=_default_lane_decision)
    queries: list[str] = field(default_factory=_empty_queries)

    async def classify(self, query: str) -> LaneDecision:
        self.queries.append(query)
        return self.decision


@dataclass(slots=True)
class FakeRetriever:
    """Returns preconfigured evidence chunks regardless of the query.

    Permission semantics belong to the real Vault retriever; the fake
    accepts (and ignores) the identity/scope arguments so the FSM call
    site stays honest.
    """

    chunks: list[EvidenceChunk] = field(default_factory=_empty_chunks)

    async def retrieve(  # noqa: PLR0913 - matches Retriever port signature
        self,
        *,
        query: str,
        lane: Lane,
        user_hash: bytes,
        groups: frozenset[str],
        collections: frozenset[str],
        as_of: str | None = None,
        limit: int = 20,
    ) -> Sequence[EvidenceChunk]:
        del query, lane, as_of, user_hash, groups, collections, limit
        return list(self.chunks)


@dataclass(slots=True)
class FakeGenerator:
    """Streams preconfigured tokens, then returns preconfigured outputs.

    ``token_batches[i]`` is streamed on call ``i``; ``outputs[i]`` is
    returned from the ``parse`` that follows. Both lists clamp at their
    last element so one-call tests don't need to pad.
    """

    token_batches: list[list[GenToken]] = field(default_factory=_empty_token_batches)
    outputs: list[ModelOutput] = field(default_factory=_empty_outputs)
    stream_calls: int = 0
    parse_calls: int = 0

    def stream(  # noqa: PLR0913 - matches Generator port signature
        self,
        *,
        query: str,
        evidence: Sequence[EvidenceChunk],
        lane: Lane,
        as_of: str | None = None,
        mode: Literal["chat", "agent"] = "chat",
        regenerate_hint: str | None = None,
    ) -> AsyncIterator[GenToken]:
        del query, evidence, lane, as_of, mode, regenerate_hint
        index = min(self.stream_calls, max(len(self.token_batches) - 1, 0))
        self.stream_calls += 1
        tokens = list(self.token_batches[index]) if self.token_batches else []
        return _aiter(tokens)

    async def parse(self, buffer: str) -> ModelOutput:
        del buffer
        index = min(self.parse_calls, max(len(self.outputs) - 1, 0))
        self.parse_calls += 1
        if not self.outputs:
            return ModelOutput(
                verdict=Refused(kind="refused", refusal_type="not_found", reason="no evidence")
            )
        return self.outputs[index]


async def _aiter(items: Sequence[GenToken]) -> AsyncIterator[GenToken]:
    for item in items:
        yield item


@dataclass(slots=True)
class FakeQuoteVerifier:
    """Delegates to the real deterministic verifier."""

    async def verify(
        self, citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
    ) -> VerificationResult:
        return verify_citations(citations, evidence)


@dataclass(slots=True)
class FakeClock:
    """Deterministic clock for tests.

    Starts at ``start``; ``advance`` moves it forward. ``now`` is a pure
    function of the current state, so an event stream re-played against a
    FakeClock seeded to the same start produces byte-identical timestamps.
    """

    start: datetime
    _current: datetime = field(init=False)

    def __post_init__(self) -> None:
        self._current = self.start

    def now(self) -> datetime:
        return self._current

    def advance(self, delta: timedelta) -> None:
        self._current = self._current + delta


__all__ = [
    "Answered",
    "FakeClock",
    "FakeGenerator",
    "FakeLaneClassifier",
    "FakeQuoteVerifier",
    "FakeRetriever",
    "Quote",
    "Refused",
]
