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

from utinix.weave.api import (
    Citation,
    EvidenceChunk,
    GenToken,
    Lane,
    LaneDecision,
    ModelOutput,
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
    ) -> AsyncIterator[GenToken]: ...

    async def parse(self, buffer: str) -> ModelOutput: ...


@runtime_checkable
class QuoteVerifier(Protocol):
    """Verifies that citations are supported by retrieved evidence."""

    async def verify(
        self, citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
    ) -> VerificationResult: ...
