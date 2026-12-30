"""In-memory fakes for Weave ports.

All ports (bar ``Clock``) are async in WK1+; the fakes match. A fake is
the minimum the FSM needs to exercise a protocol: enough knobs to drive
the paths tests want and no more.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from utinix.weave.api import (
    Answered,
    Citation,
    EvidenceChunk,
    GateVerdict,
    GenToken,
    Lane,
    LaneDecision,
    ModelOutput,
    PriorTurn,
    Quote,
    RefusalType,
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
    queries: list[str] = field(default_factory=_empty_queries)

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
        del lane, as_of, user_hash, groups, collections, limit
        self.queries.append(query)
        return list(self.chunks)


@dataclass(slots=True)
class FakeUserFiles:
    """The chat's ready files as preconfigured passages (``UserFiles``); empty: none ready.

    Like the real adapter, it hands back only passages marked ``source="user_file"``.
    """

    chunks: list[EvidenceChunk] = field(default_factory=_empty_chunks)
    queries: list[str] = field(default_factory=_empty_queries)

    async def evidence(self, *, query: str) -> Sequence[EvidenceChunk]:
        self.queries.append(query)
        return [chunk for chunk in self.chunks if chunk.source == "user_file"]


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
    history_seen: tuple[PriorTurn, ...] = ()
    query_seen: str | None = None
    evidence_seen: tuple[EvidenceChunk, ...] = ()  # what the last stream() was given
    # One entry per stream() call; ``None`` on the first attempt, then the hint for retries.
    # Tests use it to check that the FSM asks for a specific regenerate (#77).
    regenerate_hints: list[str | None] = field(default_factory=list[str | None])
    lanes_seen: list[Lane] = field(default_factory=list[Lane])  # one per stream() call

    def stream(  # noqa: PLR0913 - matches Generator port signature
        self,
        *,
        query: str,
        evidence: Sequence[EvidenceChunk],
        lane: Lane,
        as_of: str | None = None,
        mode: Literal["chat", "agent"] = "chat",
        regenerate_hint: str | None = None,
        history: Sequence[PriorTurn] = (),
    ) -> AsyncIterator[GenToken]:
        del as_of, mode
        self.lanes_seen.append(lane)
        self.query_seen = query
        self.evidence_seen = tuple(evidence)
        self.history_seen = tuple(history)
        self.regenerate_hints.append(regenerate_hint)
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
class FakeGeneralResponder:
    """``GeneralResponder`` that replays ``parts`` as text tokens; records each query."""

    parts: Sequence[str] = ("Hello! ", "How can I help?")
    queries: list[str] = field(default_factory=list[str])

    histories: list[tuple[PriorTurn, ...]] = field(default_factory=list[tuple[PriorTurn, ...]])

    async def stream(
        self, *, query: str, history: Sequence[PriorTurn] = ()
    ) -> AsyncIterator[GenToken]:
        self.queries.append(query)
        self.histories.append(tuple(history))
        for part in self.parts:
            yield GenToken(kind="text", delta=part)
        yield GenToken(kind="done")


@dataclass(slots=True)
class FakeQueryRewriter:
    """``QueryRewriter`` that maps known follow-ups to set questions; others come back as typed."""

    rewrites: Mapping[str, str] = field(default_factory=dict[str, str])
    calls: list[tuple[str, tuple[PriorTurn, ...]]] = field(
        default_factory=list[tuple[str, tuple[PriorTurn, ...]]]
    )

    rewordings: Mapping[str, str] = field(default_factory=dict[str, str])
    reworded: list[str] = field(default_factory=list[str])

    async def standalone(self, *, query: str, history: Sequence[PriorTurn]) -> str:
        self.calls.append((query, tuple(history)))
        return self.rewrites.get(query, query)

    async def reword(self, *, query: str) -> str:
        self.reworded.append(query)
        return self.rewordings.get(query, query)


@dataclass(slots=True)
class FakeQuoteVerifier:
    """Delegates to the real deterministic verifier."""

    async def verify(
        self, citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
    ) -> VerificationResult:
        return verify_citations(citations, evidence)


@dataclass(slots=True)
class FakeAuditSink:
    """Records every audit call in order; one list per kind.

    Tests assert a run produced exactly the rows it should: one
    ``started``, one of ``answered`` / ``refused``, nothing more. Call
    kwargs are kept as tuples so equality checks read tightly.
    """

    started: list[tuple[UUID, UUID, str]] = field(default_factory=list[tuple[UUID, UUID, str]])
    answered: list[tuple[UUID, UUID, str, int, int]] = field(
        default_factory=list[tuple[UUID, UUID, str, int, int]]
    )
    failed: list[tuple[UUID, UUID, str, str]] = field(
        default_factory=list[tuple[UUID, UUID, str, str]]
    )
    refused: list[tuple[UUID, UUID, str, RefusalType]] = field(
        default_factory=list[tuple[UUID, UUID, str, RefusalType]]
    )

    async def record_started(self, *, chat_id: UUID, message_id: UUID, actor_hmac: str) -> None:
        self.started.append((chat_id, message_id, actor_hmac))

    async def record_answered(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        quote_count: int,
        output_tokens: int,
    ) -> None:
        self.answered.append((chat_id, message_id, actor_hmac, quote_count, output_tokens))

    async def record_refused(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        refusal_type: RefusalType,
    ) -> None:
        self.refused.append((chat_id, message_id, actor_hmac, refusal_type))

    async def record_failed(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        error_code: str,
    ) -> None:
        self.failed.append((chat_id, message_id, actor_hmac, error_code))


class NoopAuditSink:
    """Audit sink that drops every call; only for fakes-without-audit paths.

    Production callers must wire a real sink (``VaultAuditSink`` in
    ``api/wiring.py``). This exists so unit tests that do not care about
    audit do not have to assemble a ``FakeAuditSink``, and so a legacy
    test site that constructs a ``WeavePorts`` without naming audit fails
    at import — not at runtime.
    """

    async def record_started(self, *, chat_id: UUID, message_id: UUID, actor_hmac: str) -> None:
        del chat_id, message_id, actor_hmac

    async def record_answered(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        quote_count: int,
        output_tokens: int,
    ) -> None:
        del chat_id, message_id, actor_hmac, quote_count, output_tokens

    async def record_refused(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        refusal_type: RefusalType,
    ) -> None:
        del chat_id, message_id, actor_hmac, refusal_type

    async def record_failed(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        error_code: str,
    ) -> None:
        del chat_id, message_id, actor_hmac, error_code


@dataclass(slots=True)
class FakeSafetyGate:
    """Implements ``SafetyGate``: blocks the first query/answer that contains a configured
    phrase; otherwise ``allow``. Records every call so tests can assert the gate was consulted.

    Separate rule sets for prompt and response so tests can exercise either side without
    cross-firing. Phrases are matched on casefolded substrings.
    """

    prompt_blocks: tuple[str, ...] = ()
    response_blocks: tuple[str, ...] = ()
    prompt_handovers: tuple[str, ...] = ()  # phrases that hand over instead (#419)
    response_handovers: tuple[str, ...] = ()
    refusal: str | None = None
    answer_mask: Callable[[str], str] | None = None  # Shield's answer masking (REDACT)
    prompt_calls: list[str] = field(default_factory=list[str])
    response_calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def check_prompt(self, *, query: str, request_id: str, assistant_id: str) -> GateVerdict:
        del request_id, assistant_id
        self.prompt_calls.append(query)
        folded = query.casefold()
        if any(p.casefold() in folded for p in self.prompt_blocks):
            return GateVerdict(outcome="block", reason="harm", refusal=self.refusal)
        if any(p.casefold() in folded for p in self.prompt_handovers):
            return GateVerdict(outcome="handover", reason="harm", refusal=self.refusal)
        return GateVerdict(outcome="allow")

    async def check_response(
        self, *, question: str, answer: str, request_id: str, assistant_id: str
    ) -> GateVerdict:
        del request_id, assistant_id
        self.response_calls.append((question, answer))
        folded = answer.casefold()
        if any(p.casefold() in folded for p in self.response_blocks):
            return GateVerdict(outcome="block", reason="output_safety", refusal=self.refusal)
        if any(p.casefold() in folded for p in self.response_handovers):
            return GateVerdict(outcome="handover", reason="output_safety", refusal=self.refusal)
        shown = self.answer_mask(answer) if self.answer_mask else None
        return GateVerdict(outcome="allow", text=shown)

    def mask_quote(self, quote: str) -> str:
        return self.answer_mask(quote) if self.answer_mask else quote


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
    "FakeAuditSink",
    "FakeClock",
    "FakeGenerator",
    "FakeLaneClassifier",
    "FakeQuoteVerifier",
    "FakeRetriever",
    "FakeSafetyGate",
    "NoopAuditSink",
    "Quote",
    "Refused",
]
