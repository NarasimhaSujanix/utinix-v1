"""WeaveEvent discriminated union + EventEmitter.

The 12 variants mirror ``contracts/sse/events.schema.json`` field-for-field;
``api.chat`` serializes each with ``model_dump(mode="json")`` and ships it
through ``sse_starlette.EventSourceResponse``.

The FSM holds every generated token (text + citation) in a local buffer
until ``QuoteVerifier.verify`` passes, then emits the whole batch (text,
then citation events). On a verify fail nothing from that attempt
reaches the wire (invariant I-4).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from utinix.weave.api import RefusalType
from utinix.weave.ports import Clock

_StrictModel = ConfigDict(extra="forbid", strict=True, frozen=True)
_NonEmpty = Annotated[str, StringConstraints(min_length=1)]


class _Envelope(BaseModel):
    """Fields on every SSE event (contracts/sse/events.schema.json envelope)."""

    model_config = _StrictModel

    seq: int = Field(ge=0)
    message_id: UUID
    ts: datetime


class MessageStarted(_Envelope):
    type: Literal["message.started"] = "message.started"
    model_alias: _NonEmpty
    assistant_id: str | None = None


class MessageCompleted(_Envelope):
    type: Literal["message.completed"] = "message.completed"
    outcome: Literal["answered", "partial", "refused"]
    refusal_type: Literal["not_found", "not_permitted", "out_of_scope"] | None = None
    usage: dict[str, int] | None = None


class MessageStopped(_Envelope):
    type: Literal["message.stopped"] = "message.stopped"
    reason: Literal["user", "timeout", "kill_switch"]


class ErrorEvent(_Envelope):
    type: Literal["error"] = "error"
    code: _NonEmpty
    retry_after_s: int | None = Field(default=None, ge=0)


class ThinkingDelta(_Envelope):
    type: Literal["thinking.delta"] = "thinking.delta"
    summary: str


class TextDelta(_Envelope):
    type: Literal["text.delta"] = "text.delta"
    text: str


class BlockEvent(_Envelope):
    type: Literal["block"] = "block"
    block_type: _NonEmpty
    block: dict[str, object]


class CitationEvent(_Envelope):
    type: Literal["citation"] = "citation"
    ref: int = Field(ge=1)
    document_version_id: _NonEmpty
    clause_id: _NonEmpty
    title: _NonEmpty
    page: int | None = Field(default=None, ge=1)
    quote: _NonEmpty
    # ``user_file``: the quote is from a file the user attached to this chat, not one of the
    # utility's documents (I-4, ADR 0035). Absent (``None``) for the utility's documents.
    source: Literal["user_file"] | None = None
    # The chunk the quote came from, so the API can store the citation (#134). Not part of the
    # SSE contract: excluded from every dump, so it never reaches the wire.
    chunk_id: str | None = Field(default=None, exclude=True)


class ToolStarted(_Envelope):
    type: Literal["tool.started"] = "tool.started"
    call_id: _NonEmpty
    tool: _NonEmpty
    label: _NonEmpty


class ToolFinished(_Envelope):
    type: Literal["tool.finished"] = "tool.finished"
    call_id: _NonEmpty
    status: Literal["ok", "denied", "failed"]


class ResearchStep(_Envelope):
    type: Literal["research.step"] = "research.step"
    step: int = Field(ge=1)
    label: _NonEmpty


class Heartbeat(_Envelope):
    type: Literal["heartbeat"] = "heartbeat"


WeaveEvent = Annotated[
    MessageStarted
    | MessageCompleted
    | MessageStopped
    | ErrorEvent
    | ThinkingDelta
    | TextDelta
    | BlockEvent
    | CitationEvent
    | ToolStarted
    | ToolFinished
    | ResearchStep
    | Heartbeat,
    Field(discriminator="type"),
]


@dataclass(slots=True)
class EventEmitter:
    """Produces WeaveEvents with monotonically increasing ``seq`` and clock-sourced ``ts``.

    One emitter per run. Instantiate inside the FSM after resolving
    ``message_id``; pass the clock from WeavePorts so timestamps are
    deterministic in tests.
    """

    message_id: UUID
    clock: Clock
    _seq: int = field(init=False, default=0)

    def _next(self) -> tuple[int, datetime]:
        seq = self._seq
        self._seq += 1
        return seq, self.clock.now()

    def started(self, *, model_alias: str, assistant_id: str | None) -> MessageStarted:
        seq, ts = self._next()
        return MessageStarted(
            seq=seq,
            message_id=self.message_id,
            ts=ts,
            model_alias=model_alias,
            assistant_id=assistant_id,
        )

    def thinking_delta(self, summary: str) -> ThinkingDelta:
        seq, ts = self._next()
        return ThinkingDelta(seq=seq, message_id=self.message_id, ts=ts, summary=summary)

    def notice(self, *, kind: Literal["guard", "info"], text: str) -> BlockEvent:
        """A ``notice`` block (contracts/blocks/notice.schema.json); ``guard`` is Shield's."""
        seq, ts = self._next()
        return BlockEvent(
            seq=seq,
            message_id=self.message_id,
            ts=ts,
            block_type="notice",
            block={"type": "notice", "kind": kind, "text": text},
        )

    def block(self, block: dict[str, object]) -> BlockEvent:
        """One answer block (contracts/blocks/<type>.schema.json), already verified and masked."""
        seq, ts = self._next()
        return BlockEvent(
            seq=seq,
            message_id=self.message_id,
            ts=ts,
            block_type=str(block["type"]),
            block=block,
        )

    def text_delta(self, text: str) -> TextDelta:
        seq, ts = self._next()
        return TextDelta(seq=seq, message_id=self.message_id, ts=ts, text=text)

    def research_step(self, *, step: int, label: str) -> ResearchStep:
        seq, ts = self._next()
        return ResearchStep(seq=seq, message_id=self.message_id, ts=ts, step=step, label=label)

    def tool_started(self, *, call_id: str, tool: str, label: str) -> ToolStarted:
        seq, ts = self._next()
        return ToolStarted(
            seq=seq,
            message_id=self.message_id,
            ts=ts,
            call_id=call_id,
            tool=tool,
            label=label,
        )

    def tool_finished(
        self, *, call_id: str, status: Literal["ok", "denied", "failed"]
    ) -> ToolFinished:
        seq, ts = self._next()
        return ToolFinished(
            seq=seq, message_id=self.message_id, ts=ts, call_id=call_id, status=status
        )

    def citation(  # noqa: PLR0913 - mirrors contracts/sse citation payload
        self,
        *,
        ref: int,
        document_version_id: str,
        clause_id: str,
        title: str,
        page: int | None,
        quote: str,
        chunk_id: str | None = None,
        source: Literal["user_file"] | None = None,
    ) -> CitationEvent:
        seq, ts = self._next()
        return CitationEvent(
            seq=seq,
            message_id=self.message_id,
            ts=ts,
            ref=ref,
            document_version_id=document_version_id,
            clause_id=clause_id,
            title=title,
            page=page,
            quote=quote,
            chunk_id=chunk_id,
            source=source,
        )

    def heartbeat(self) -> Heartbeat:
        seq, ts = self._next()
        return Heartbeat(seq=seq, message_id=self.message_id, ts=ts)

    def message_completed(
        self,
        *,
        outcome: Literal["answered", "partial", "refused"],
        refusal_type: RefusalType | None,
        usage: dict[str, int] | None,
    ) -> MessageCompleted:
        seq, ts = self._next()
        return MessageCompleted(
            seq=seq,
            message_id=self.message_id,
            ts=ts,
            outcome=outcome,
            refusal_type=refusal_type.value if refusal_type is not None else None,
            usage=usage,
        )

    def message_stopped(
        self, *, reason: Literal["user", "timeout", "kill_switch"]
    ) -> MessageStopped:
        seq, ts = self._next()
        return MessageStopped(seq=seq, message_id=self.message_id, ts=ts, reason=reason)

    def error(self, *, code: str, retry_after_s: int | None = None) -> ErrorEvent:
        seq, ts = self._next()
        return ErrorEvent(
            seq=seq, message_id=self.message_id, ts=ts, code=code, retry_after_s=retry_after_s
        )
