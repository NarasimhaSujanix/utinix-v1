"""Protocols Weave depends on.

The async rewrite (WK1 of the top-1% design) replaces the sync Retriever/
Generator/LaneClassifier/QuoteVerifier Protocols with their async
equivalents and adds a ``Clock`` port so the FSM never reads wall time
directly (determinism for WK4 replay).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

from utinix.weave.api import (
    Citation,
    EvidenceChunk,
    GateVerdict,
    GenToken,
    Lane,
    LaneDecision,
    ModelOutput,
    PriorTurn,
    RefusalType,
    VerificationResult,
)


@runtime_checkable
class GatewayFailure(Protocol):
    """A gateway error, recognised without importing Conduit (ADR 0012).

    Mirrors ``utinix.conduit.ports.GatewayFailure``: every Conduit ``GatewayError``
    satisfies it. The FSM checks a caught exception with ``isinstance``, sends ``code`` and
    ``retry_after_s`` in its own ``error`` event, and re-raises anything else.
    """

    @property
    def code(self) -> str: ...

    @property
    def retry_after_s(self) -> int | None: ...

    def sse_error(self) -> dict[str, object]: ...


class PortFailure(Exception):
    """A Weave port call (classify, retrieve, generate, verify) failed in a bounded way.

    Adapters map their own typed errors (Cortex's ``CortexError``, future port failures)
    to this exception so Weave can turn them into one ``error`` SSE event followed by
    ``message.completed{refused}``. Conduit's own errors travel as ``GatewayFailure``
    (ADR 0012) and never pass through ``PortFailure``. A plain class, not a frozen
    dataclass: ``contextlib`` assigns ``__traceback__`` on exceptions that pass through it.
    """

    def __init__(
        self,
        *,
        code: str,
        refusal_type: RefusalType | None,
        retry_after_s: int | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.refusal_type = refusal_type
        self.retry_after_s = retry_after_s


@runtime_checkable
class Clock(Protocol):
    """Source of wall-clock time.

    The orchestrator must never call ``datetime.now`` directly so the
    replay-driven executor in WK4 stays deterministic. Every ``ts`` on an
    emitted ``WeaveEvent`` is sourced from this port.
    """

    def now(self) -> datetime: ...


@runtime_checkable
class LaneClassifier(Protocol):
    """Classifies a query into a lane and extracts any as-of cue.

    Implemented by Cortex using the Swift tier (plan §3.3, §4.4 step 4).
    """

    async def classify(self, query: str) -> LaneDecision: ...


@runtime_checkable
class Retriever(Protocol):
    """Returns evidence chunks the caller is allowed to see.

    Permission filtering is enforced by the Vault implementation (I-5) —
    Weave passes the identity (``user_hash``, ``groups``) and the scope
    (``collections``) through, never decides. Identity is required, not
    defaulted: an identity-less call is a bug the type checker must
    catch before runtime (I-2). ``as_of`` stays ``str`` for WK1 and will
    align with Vault's aware-datetime signature in WK2 (see
    ``docs/adr/0018-weave-event-contract.md`` for the migration note).
    """

    async def retrieve(  # noqa: PLR0913 - explicit args for identity (I-2) + scope (I-5)
        self,
        *,
        query: str,
        lane: Lane,
        user_hash: bytes,
        groups: frozenset[str],
        collections: frozenset[str],
        as_of: str | None = None,
        limit: int = 20,
    ) -> Sequence[EvidenceChunk]: ...


@runtime_checkable
class Generator(Protocol):
    """Streams the model's answer (one ``GenToken`` at a time) then parses.

    ``stream`` is an async generator. The FSM accumulates the raw JSON
    buffer, then calls ``parse`` for a strict Pydantic decode (one
    regenerate on ``ValidationError``, then typed refusal — design §5.4).
    """

    def stream(  # noqa: PLR0913 - explicit args keep the call site auditable
        self,
        *,
        query: str,
        evidence: Sequence[EvidenceChunk],
        lane: Lane,
        as_of: str | None = None,
        mode: Literal["chat", "agent"] = "chat",
        regenerate_hint: str | None = None,
        history: Sequence[PriorTurn] = (),
    ) -> AsyncIterator[GenToken]: ...

    async def parse(self, buffer: str) -> ModelOutput: ...


@runtime_checkable
class UserFiles(Protocol):
    """The chat's own attached files (the Lens file flow, ADR 0035).

    The composition root binds the chat and its verified owner (I-2); the store reads them as
    that owner under row-level security (I-5). The FSM asks for them on a general or small-talk
    question ("summarise this file"), and on a policy or draft question the utility's documents
    could not answer (a follow-up about the file, ADR 0035 amendment of 30 Dec). It answers
    from them only, with verified quotes cited as the user's file, never as policy (I-4).
    """

    async def evidence(self, *, query: str) -> Sequence[EvidenceChunk]:
        """Passages of the chat's ready files for ``query``; empty when it has none ready.

        Small files come whole, in document order; larger ones as the best search matches.
        Every passage has ``source="user_file"``. No score threshold: the quote verifier, not
        the reranker, decides whether the answer stands.
        """
        ...


class GeneralResponder(Protocol):
    """Plain replies for greetings and general questions (ADR 0021).

    Used only for the ``chit_chat`` and ``out_of_scope`` lanes: no retrieval, no sources, no
    citations, and never a statement of the utility's own rules (those go through the policy
    lane and I-4). ``stream`` is an async generator of text tokens, then one ``done``.
    """

    def stream(
        self, *, query: str, history: Sequence[PriorTurn] = ()
    ) -> AsyncIterator[GenToken]: ...


class QueryRewriter(Protocol):
    """Turns a follow-up into a question that stands on its own (ADR 0022).

    Given the chat so far (masked, oldest first) and the new message, return the message as a
    complete question: "How long is it for the third child?" after a maternity-leave answer
    becomes a question about maternity leave for the third child. A message that already
    stands alone, or is small talk, comes back unchanged. The result only routes and searches:
    an answer still cites verified quotes or is refused (I-4).
    """

    async def standalone(self, *, query: str, history: Sequence[PriorTurn]) -> str: ...

    async def reword(self, *, query: str) -> str:
        """The question in the words the utility's documents use ("what documents are needed
        for a new connection" -> "what must a complete application for a new LT connection
        include"), for one more search when the first finds nothing relevant. Never adds
        facts; the answer is still held to verified quotes (I-4)."""
        ...


@runtime_checkable
class SafetyGate(Protocol):
    """Shield's prompt and response rails, fronted so the FSM never depends on Shield types.

    One adapter wraps Shield's ``check_input`` / ``check_output`` and returns a ``GateVerdict``.
    The adapter resolves SHADOW vs ENFORCE from policy and records every rail result to the
    Shield decision log; the FSM only acts on the effective outcome. The two methods must
    never raise: a classifier-unavailable failure comes back as ``GateVerdict("allow")`` plus
    a decision-log row with ``outcome=BLOCK`` iff the rail is marked ``fail_closed`` in
    policy (none are, in P0). I-1: the gate never returns user text; ``refusal`` is a short
    localized message built from policy, not from the input.
    """

    async def check_prompt(
        self, *, query: str, request_id: str, assistant_id: str
    ) -> GateVerdict: ...

    async def check_response(
        self,
        *,
        question: str,
        answer: str,
        request_id: str,
        assistant_id: str,
    ) -> GateVerdict: ...

    def mask_quote(self, quote: str) -> str:
        """A citation quote masked as answers are, so a number masked in the answer cannot
        reach the user through its quote."""
        ...


@runtime_checkable
class QuoteVerifier(Protocol):
    """Verifies that citations are supported by retrieved evidence."""

    async def verify(
        self, citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
    ) -> VerificationResult: ...


@runtime_checkable
class AuditSink(Protocol):
    """Records one audit row per FSM transition for CERT-In (I-11, 180-day retention).

    The FSM calls one of these per chat answer:
    - ``record_started`` once, as the answer run begins;
    - ``record_answered`` on a verified answer (with quote count + output tokens);
    - ``record_refused`` on a typed refusal (with the ``refusal_type``);
    - ``record_failed`` when the run ends without an answered or refused row
      (an untyped ``PortFailure``, a ``GatewayFailure``, or an unexpected
      exception), so Pulse's trace lookup (#539) can tell a failure from one
      still running. ``error_code`` is a short code string from a known set:
      ``internal`` for an unexpected exception, otherwise the ``.code`` of
      the typed ``PortFailure`` or ``GatewayFailure`` (themselves I-1-shaped
      constants), never exception text.

    A caller-side cancellation (``asyncio.CancelledError``) is re-raised with
    no row: the run is still structurally incomplete at that point, and
    ``api.chat`` is responsible for emitting ``message.stopped{user}`` and
    marking the trace stopped-by-user there (I-1: nothing of the user's text
    is ever logged by this record).

    Implementers write to ``utinix_audit`` via Vault's ``AuditRepository``; the
    adapter in ``api/wiring.py`` is the only piece that bridges the two walls.
    A sink that raises must be caught by the adapter — a failure to write an
    audit row does not abort the answer in P0 (PR #55 G1 tightening is tracked
    in the playbook's uncertain-points section).

    Identity: ``actor_hmac`` comes from Keystone's HMAC over the user id (I-1, I-2);
    the FSM passes it opaque, the sink turns it into the Vault row.
    """

    async def record_started(self, *, chat_id: UUID, message_id: UUID, actor_hmac: str) -> None: ...

    async def record_answered(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        quote_count: int,
        output_tokens: int,
    ) -> None: ...

    async def record_refused(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        refusal_type: RefusalType,
    ) -> None: ...

    async def record_failed(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        error_code: str,
    ) -> None: ...
