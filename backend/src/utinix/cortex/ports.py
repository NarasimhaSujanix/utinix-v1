"""Ports: the only way other layers reach a model.

Callers name an alias (``reason``, ``draft``, ``swift``, ``embed``, ``rerank``), never a model,
a URL or a vendor. Swapping the model behind an alias is a catalogue change plus a Proof run;
no caller changes. Every port has a fake in ``fakes.py`` for unit tests.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal, Protocol, runtime_checkable

type JsonSchema = Mapping[str, Any]
type Vector = tuple[float, ...]


class ChatAlias(StrEnum):
    """Generation aliases. reason, draft and swift share one model server with different
    settings; guard is a separate, smaller safety model (Qwen3Guard-Gen); claude is an outside
    model, reached through the LiteLLM proxy (ADR 0030)."""

    REASON = "reason"  # grounded answers: thinking off, short output, first word fast
    DRAFT = "draft"  # letters, tables, files: thinking capped, long output
    SWIFT = "swift"  # small classification and rewrite tasks: tiny output
    GUARD = "guard"  # safety moderation (Qwen3Guard-Gen): a verdict Shield reads, never shown
    # Answers written by Claude (Anthropic) through the LiteLLM proxy, only when the user picks it
    # in the model menu and the server has it switched on (ADR 0030). The prompt leaves the box.
    CLAUDE = "claude"


Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True, slots=True)
class OutputSchema:
    """A JSON schema the model is constrained to by the engine (xgrammar), not by prompting."""

    name: str
    schema: JsonSchema


@dataclass(frozen=True, slots=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True, slots=True)
class TextDelta:
    """A piece of visible output. Hidden reasoning is never surfaced or logged."""

    text: str


@dataclass(frozen=True, slots=True)
class Finished:
    finish_reason: str
    usage: Usage
    model: str
    # LiteLLM's `x-litellm-call-id` reply header (ADR 0033): joins Conduit's request log to the
    # proxy's spend log. None from vLLM directly, or when the header is absent or malformed.
    call_id: str | None = None


type ChatEvent = TextDelta | Finished


@dataclass(frozen=True, slots=True)
class ChatResult:
    text: str
    finish_reason: str
    usage: Usage
    model: str


@dataclass(frozen=True, slots=True)
class RerankHit:
    index: int  # position in the documents passed in
    score: float


# "refused": the LiteLLM proxy turned the call down for a spent budget (#578); not a model fault.
Outcome = Literal[
    "ok", "timeout", "overloaded", "unavailable", "bad_output", "cancelled", "refused", "error"
]


@dataclass(frozen=True, slots=True)
class CallRecord:
    """Telemetry for one model call. Numbers and ids only: never prompts, answers or names (I-1)."""

    alias: str
    model: str
    outcome: Outcome
    latency_ms: float
    first_token_ms: float | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    items: int = 0  # texts embedded or documents reranked
    extra: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True, slots=True)
class CallTag:
    """Who a chat call is for, as the LiteLLM proxy needs it for budgets (#578, ADR 0033).

    ``user`` is Conduit's HMAC of the verified user id, never a name, email or raw id (I-1);
    the proxy keeps per-user budgets under it. ``key`` is the department's virtual key, or
    ``None`` for the proxy's default key. Cortex sends both to the proxy's origin only; a call
    straight to vLLM carries neither.
    """

    user: str
    key: str | None = field(default=None, repr=False)


@runtime_checkable
class ChatModelPort(Protocol):
    def stream(  # noqa: PLR0913 - ChatModelPort's keyword options
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        tag: CallTag | None = None,
        on_call_id: Callable[[str], None] | None = None,
    ) -> AsyncIterator[ChatEvent]:
        """Yield visible text as it is generated, then exactly one ``Finished``.

        ``on_call_id`` is called once with the LiteLLM proxy's call id as soon as the reply
        headers arrive (#579), before any text, so a caller keeps it even when the stream then
        fails, times out or is abandoned. Never called by the direct engine; must not raise.
        """
        ...

    async def complete(
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        tag: CallTag | None = None,
    ) -> ChatResult: ...


@runtime_checkable
class EmbedderPort(Protocol):
    async def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "document"]
    ) -> list[Vector]: ...


@runtime_checkable
class RerankerPort(Protocol):
    async def rerank(
        self, query: str, documents: Sequence[str], *, top_n: int | None = None
    ) -> list[RerankHit]:
        """Return hits ordered by score, highest first."""
        ...


@runtime_checkable
class CallObserver(Protocol):
    """Implemented by Pulse. Cortex reports every call; it never decides where metrics go."""

    def record(self, call: CallRecord) -> None: ...


class NullObserver:
    def record(self, call: CallRecord) -> None:
        del call


OcrReader = Literal["ocr", "ocr_lite"]
"""``ocr`` is the page-level vision model, ``ocr_lite`` the line OCR."""


@runtime_checkable
class OcrReaderPort(Protocol):
    """Reads the text on one page picture. The reply is the reader's own JSON, not checked: the
    caller parses it as hostile input."""

    async def read(self, image: bytes, *, reader: OcrReader, media_type: str) -> object:
        """Raises `ModelUnavailable`, `ModelTimeout` or `ModelOverloaded` for an outage, and
        `InvalidModelOutput` when the reader answered but could not read this page."""
        ...


@dataclass(frozen=True, slots=True)
class LiteLLMTeam:
    """One team as the proxy reports it. Budgets are in the proxy's spend unit (the
    catalogue's price unit, rupees per million tokens: ADR 0033)."""

    team_id: str
    alias: str
    models: tuple[str, ...]
    max_budget: float | None
    budget_duration: str | None
    managed: bool = False  # made by the department sync (metadata managed_by: utinix-sync)
