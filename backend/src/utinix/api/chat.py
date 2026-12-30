"""POST /api/v1/chats/{chat_id}/messages: one grounded answer, streamed as SSE (CH-32).

Contract: ``contracts/openapi/chat.yaml`` (postChatMessage) and
``contracts/sse/events.schema.json``.
Weave decides what is said; this module only checks the caller and the body, runs Weave, and
writes its events to the wire. The question is masked by Shield before Weave, retrieval or a
model sees it (CH-33, I-6), and is never logged (I-1).

The chat must be the caller's (createChat in ``chats.py``); another user's chat answers 404
(CH-35). The masked question is stored before Weave runs, and the answer with its citations
when ``message.completed`` is reached (#134). A client that disconnects mid-answer leaves the
question without a reply, and the running answer is cancelled so it stops burning model time.

``POST /messages/:mid:stop`` (CH-20, #134) cancels a running answer: the live stream then
carries ``message.stopped{reason: "user"}``, and the question stays stored without a reply — a
partial answer is never stored. An idle stream sends the contract's ``heartbeat`` every 15 s.
P0 is single-process: the running-answer registry lives in the serving worker, so a stop that
lands on another worker answers 404.

Owner: Weave (Madhan).
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Self
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from utinix.api.auth import authenticate
from utinix.api.wiring import ChatServices
from utinix.contracts.text import MaskedText
from utinix.pulse import METRICS
from utinix.shield import api as shield
from utinix.vault.ports import (
    AssistantReply,
    BufferedEvent,
    NewCitation,
    RefusalReason,
    Requester,
    StoredMessage,
)
from utinix.weave import ChatAnswerRequest, PriorTurn, WeaveEvent, run_chat_answer
from utinix.weave.internal.events import (
    BlockEvent,
    CitationEvent,
    ErrorEvent,
    Heartbeat,
    MessageCompleted,
    MessageStopped,
    TextDelta,
)

_log = logging.getLogger("utinix.api")

router = APIRouter()


class NewMessage(BaseModel):
    """``#/components/schemas/NewMessage`` in the chat contract.

    The question arrives as ``content`` (the CLI and the original contract) or ``text`` (the
    chat SPA's field name); exactly one key is required and it must not be null. The optional
    SPA fields are recorded on the answer run. ``modelId`` picks the alias that writes the
    answer: ``claude`` when the server has it switched on (ADR 0030), our ``reason`` otherwise.
    Fields Weave cannot honour yet (files, research, styleId, connectors) are rejected, never
    silently dropped.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, protected_namespaces=())

    content: str | None = Field(default=None, min_length=1, max_length=4000)
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    model_id: str | None = Field(default=None, max_length=64, alias="modelId")
    assistant_id: str | None = Field(default=None, max_length=64, alias="assistantId")
    show_thinking: bool = Field(default=False, alias="showThinking")

    @model_validator(mode="after")
    def _exactly_one_question(self) -> Self:
        """Mirror the contract's oneOf: exactly one question key present, and not null."""
        present = self.model_fields_set & {"content", "text"}
        if len(present) != 1:
            msg = "exactly one of content or text is required"
            raise ValueError(msg)
        if (self.content if "content" in present else self.text) is None:
            msg = "the question must not be null"
            raise ValueError(msg)
        return self

    @property
    def question(self) -> str:
        """The question, from whichever of the two fields the client used (validator-checked)."""
        return self.content if self.content is not None else self.text or ""


def problem(status: int, code: str, title: str) -> JSONResponse:
    """RFC 9457 problem details with a stable ``code`` (contract ``Problem``)."""
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, "code": code},
        status_code=status,
        media_type="application/problem+json",
    )


def sse_frame(event: WeaveEvent) -> str:
    """One SSE frame: ``id`` is the event's ``seq``, ``data`` its JSON.

    Unset fields are left out rather than sent as null: the SSE schema allows null only for
    ``page`` and ``assistant_id``, and requires neither, while ``refusal_type`` and ``usage``
    on ``message.completed`` must be absent, not null, when they do not apply.
    """
    data = event.model_dump_json(exclude_none=True)
    return f"id: {event.seq}\nevent: {event.type}\ndata: {data}\n\n"


Keep = Callable[[AssistantReply], Awaitable[None]]
_READ_LIMIT = 1000  # Vault's cap; history() returns the oldest rows first, the newest are kept
_CITE_MARK = re.compile(r"\s*\[\d+\]")
_HEARTBEAT_S = 15.0  # contracts/sse: "Sent every 15 s while the stream is idle"


class _Stop:
    """Sentinel: the stop endpoint (or a departing client) cancelled this run (CH-20)."""


class _Done:
    """Sentinel: the answer finished; ``message.completed`` was queued before it."""


class _Fail:
    """Sentinel: the run raised; the stream closes with error + completed{refused} (#74)."""


_RunItem = WeaveEvent | _Stop | _Done | _Fail


def _new_queue() -> asyncio.Queue[_RunItem]:
    return asyncio.Queue()


@dataclass
class _Run:
    """One in-flight answer, addressable by its message id (#134).

    The registry is per process: P0 serves one worker (``cli/utinix`` runs a single uvicorn),
    and a stop that lands on another worker answers 404 rather than pretending.
    """

    message_id: UUID
    requester: Requester
    queue: asyncio.Queue[_RunItem] = field(default_factory=_new_queue)
    task: asyncio.Task[None] | None = None
    # True once a stop has been accepted. A repeat stop (double-click, retry) is a no-op: cancel
    # fires only once, so Weave's cleanup never takes a second CancelledError mid-unwind.
    stopping: bool = False


RUNS: dict[UUID, _Run] = {}


async def _pump(
    run: _Run, events: AsyncIterator[WeaveEvent], keep: Keep | None, buffer: Buffer | None = None
) -> None:
    """Drive Weave into the run's queue.

    The answer is stored before its ``message.completed`` is queued, so the client can never
    hear "complete" for something Vault does not have. Cancellation -- the stop endpoint, or
    the consumer giving up when the client leaves -- becomes a terminal sentinel instead of a
    dead stream: ``_Stop`` lets the live client see ``message.stopped`` (CH-20), and an escaped
    exception keeps the #74 promise of a clean close.

    When ``buffer`` is given, each event is appended to Vault's replay buffer *before* it is
    queued (CH-51, #306): a client that drops mid-stream reconnects with ``Last-Event-ID`` and
    gets what it missed within the 5-minute window. A buffer failure is logged but never aborts
    the live stream — the live client takes priority over a hypothetical reconnector.
    """
    text: list[str] = []
    citations: list[NewCitation] = []
    notices: list[str] = []  # Shield's guard notices: a handover's helpline (#419)
    try:
        async for event in events:
            if isinstance(event, TextDelta):
                text.append(event.text)
            elif isinstance(event, CitationEvent):
                citations.append(_stored_citation(event))
            elif isinstance(event, BlockEvent):
                notices += _guard_notice(event)
            elif isinstance(event, MessageCompleted):
                if keep is not None:
                    # A handover sends no answer text, only Shield's notice: store the notice,
                    # so the helpline is still there when the chat is opened again.
                    body = "".join(text) or "\n\n".join(notices)
                    await keep(reply_from(event, body, citations))
                _log.info("api.chat.completed", extra={"utinix.answer.outcome": event.outcome})
            if buffer is not None:
                try:
                    await buffer(event)
                except Exception:  # noqa: BLE001 - buffer failure never kills the live stream
                    _log.exception(
                        "api.chat.buffer_append_failed",
                        extra={"utinix.message_id": str(event.message_id)},
                    )
            run.queue.put_nowait(event)
        run.queue.put_nowait(_Done())
    except asyncio.CancelledError:
        run.queue.put_nowait(_Stop())
    except Exception:  # noqa: BLE001 - last line of defence: a clean SSE close beats a dead stream (#74)
        _log.exception("api.chat.pump_failed", extra={"utinix.message_id": str(run.message_id)})
        run.queue.put_nowait(_Fail())
    finally:
        RUNS.pop(run.message_id, None)


async def _stream(run: _Run, heartbeat_s: float = _HEARTBEAT_S) -> AsyncIterator[str]:
    """Frame a run's events as SSE, with the contract's idle heartbeat.

    Synthetic frames continue the seq after the last real event: ``message.stopped`` once on
    a stop, ``error`` + ``message.completed{refused}`` on a failed run (#74's clean close).
    A heartbeat reuses the current seq -- it is not an answer event and must not shift the
    numbering the client tracks. When this stream ends for any reason the run is cancelled:
    a client that left must not leave a model generating.
    """
    message_id = run.message_id
    last_seq = -1
    try:
        while True:
            try:
                item: WeaveEvent | _Stop | _Done | _Fail = await asyncio.wait_for(
                    run.queue.get(), timeout=heartbeat_s
                )
            except TimeoutError:
                if run.task is not None and run.task.done() and run.task.cancelled():
                    item = _Stop()  # cancelled before the pump ever started
                else:
                    yield sse_frame(
                        Heartbeat(seq=max(last_seq, 0), message_id=message_id, ts=datetime.now(UTC))
                    )
                    continue
            if isinstance(item, _Done):
                return
            if isinstance(item, _Stop):
                yield sse_frame(
                    MessageStopped(
                        seq=last_seq + 1,
                        message_id=message_id,
                        ts=datetime.now(UTC),
                        reason="user",
                    )
                )
                return
            if isinstance(item, _Fail):
                now = datetime.now(UTC)
                yield sse_frame(
                    ErrorEvent(
                        seq=last_seq + 1, message_id=message_id, ts=now, code="internal_error"
                    )
                )
                yield sse_frame(
                    MessageCompleted(
                        seq=last_seq + 2, message_id=message_id, ts=now, outcome="refused"
                    )
                )
                return
            last_seq = item.seq
            yield sse_frame(item)
    finally:
        live = RUNS.get(message_id)
        if live is not None and live.task is not None and not live.task.done():
            live.task.cancel()
        RUNS.pop(message_id, None)


def prior_turns(history: Sequence[StoredMessage], limit: int) -> tuple[PriorTurn, ...]:
    """The chat so far for the Generator: answered exchanges, oldest first, newest ``limit`` kept.

    A question goes in only with its ``answered`` reply, so roles alternate user/assistant as
    chat templates require and the model never takes a refusal or a failed reply as context.
    An exchange whose question is on Shield's abuse list is left out too, as a refusal is, so
    the model never carries an insult forward (#534). An earlier answer's ``[N]`` markers are
    dropped: they number that answer's sources, not this one's. Texts are as Vault stores them,
    masked (I-6).
    """
    turns: list[PriorTurn] = []
    for question, reply in itertools.pairwise(history):
        if (
            question.role == "user"
            and reply.role == "assistant"
            and reply.status == "answered"
            and question.text is not None
            and reply.text is not None
            and not shield.has_abusive_words(question.text.value)
        ):
            answer = _CITE_MARK.sub("", reply.text.value)
            turns += [PriorTurn("user", question.text.value), PriorTurn("assistant", answer)]
    keep = max(limit, 0) // 2 * 2
    return tuple(turns[len(turns) - keep :]) if keep else ()


_REASONS: dict[str, RefusalReason] = {
    "not_found": "not_found",
    "not_permitted": "no_permission",
    "out_of_scope": "out_of_scope",
}


def _guard_notice(event: BlockEvent) -> list[str]:
    block = event.block
    if event.block_type == "notice" and block.get("kind") == "guard":
        text = block.get("text")
        if isinstance(text, str) and text:
            return [text]
    return []


def _stored_citation(event: CitationEvent) -> NewCitation:
    if event.chunk_id is None:
        msg = "a citation without its chunk cannot be stored"
        raise ValueError(msg)
    clause = None if event.clause_id == event.chunk_id else UUID(event.clause_id)
    return NewCitation(UUID(event.chunk_id), UUID(event.document_version_id), event.quote, clause)


def reply_from(
    completed: MessageCompleted, text: str, citations: list[NewCitation]
) -> AssistantReply:
    """The stored form of one answer, masked like every stored text (I-6).

    An answer is written from the utility's documents, so it is masked as one: identifiers
    (Aadhaar, phone, consumer numbers) go, a document's names stay ("Dr B R Ambedkar Jayanti",
    an officer). The user's own text was masked at ingress, so no name of theirs reaches it.
    """
    if completed.outcome != "refused":
        body = shield.mask_document(text).text if text else None
        return AssistantReply("answered", body, citations=citations)
    reason = _REASONS.get(completed.refusal_type or "")
    if reason is None:  # refused with no type: the stream failed (an ``error`` event)
        return AssistantReply("error")
    return AssistantReply("refused", refusal_reason=reason)


Buffer = Callable[[WeaveEvent], Awaitable[None]]


def _buffered(event: WeaveEvent) -> BufferedEvent:
    """Pack a WeaveEvent for the server replay buffer (CH-51). The payload is the SSE wire
    body: `model_dump_json`'s shape, so a replayed frame is byte-identical to the live one."""
    payload = event.model_dump(mode="json", exclude_none=True)
    return BufferedEvent(seq=event.seq, event_type=event.type, payload=payload)


async def timed_answer(
    events: AsyncIterator[WeaveEvent], started: float
) -> AsyncIterator[WeaveEvent]:
    """The answer's events, unchanged, timed for Pulse: to the first answer text and to the
    end, by outcome (``utinix_answer_*``). Counts only, never content (I-1)."""
    first_text: float | None = None
    outcome = "error"
    try:
        async for event in events:
            if first_text is None and isinstance(event, TextDelta | BlockEvent):
                first_text = time.perf_counter() - started
            if isinstance(event, MessageCompleted):
                outcome = event.outcome
            elif isinstance(event, MessageStopped):
                outcome = "stopped"
            yield event
    finally:
        METRICS.answer_timing(outcome, time.perf_counter() - started, first_text)


# The model menu (ADR 0030). ``contextLen`` is the gateway's window, the same for every model.
_OUR_MODEL: dict[str, object] = {
    "id": "reason",
    "name": "Utinix Reason",
    "desc": "Our own model, on our servers",
    "contextLen": 32_768,
    "enabled": True,
    "external": False,
}
_CLAUDE_MODEL: dict[str, object] = {
    "id": "claude",
    "name": "Claude Haiku (Anthropic)",
    "desc": "Interim: the question and passages are sent to Anthropic",
    "contextLen": 32_768,
    "enabled": True,
    "external": True,
}


@router.get("/api/v1/models", operation_id="listModels")
async def list_models(request: Request) -> Response:
    """The models a user may pick in the composer. Claude is listed only when switched on."""
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    if services is None:
        return problem(503, "chat_unavailable", "Chat is not configured on this server")
    principal = await authenticate(request)  # Keystone's session, or the dev principal (I-2)
    if isinstance(principal, JSONResponse):
        return principal
    models = [_OUR_MODEL, _CLAUDE_MODEL] if services.claude_enabled else [_OUR_MODEL]
    return JSONResponse(models, headers={"Cache-Control": "no-store"})


@router.post("/api/v1/chats/{chat_id}/messages", operation_id="postChatMessage")
async def post_chat_message(chat_id: str, request: Request) -> Response:
    started = time.perf_counter()
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    if services is None:
        return problem(503, "chat_unavailable", "Chat is not configured on this server")
    principal = await authenticate(request)  # Keystone's session, or the dev principal (I-2)
    if isinstance(principal, JSONResponse):
        return principal
    try:
        chat = UUID(chat_id)
        body = NewMessage.model_validate_json(await request.body())
    except (ValueError, ValidationError):
        return problem(400, "invalid_request", "The chat id or the message is not valid")
    alias = services.answer_alias(body.model_id)
    if alias is None:  # Claude picked, but off on this server: refuse, never answer with another
        return problem(400, "model_unavailable", "That model is not switched on on this server")

    message_id = uuid4()
    # The caller's own name (from the verified session, I-2) is the one name a self-introduction
    # leaves unmasked, so the assistant can greet them by it (#CH-33); every other name is masked.
    question = shield.mask(body.question, own_name=principal.display_name or None)
    who = services.requester_for(principal)  # the stop endpoint checks ownership against this
    keep: Keep | None = None
    history: tuple[PriorTurn, ...] = ()
    if services.chats is not None and services.messages is not None:
        messages = services.messages
        earlier = await messages.history(who, chat, limit=_READ_LIMIT)  # [] if not the caller's
        history = prior_turns(earlier, services.history_limit)
        try:
            await messages.add_user_message(who, chat, question, request_id=message_id)
        except LookupError:
            return problem(404, "chat_not_found", "No such chat")

        async def keep_reply(reply: AssistantReply) -> None:
            await messages.add_reply(who, chat, reply, request_id=message_id)

        keep = keep_reply
    answer = ChatAnswerRequest(
        message_id=message_id,
        chat_id=chat,
        thread_id=chat,
        query=question.value,
        assistant_id=body.assistant_id,
        stream_thinking=body.show_thinking,
        user_hash=services.user_hash(principal),
        actor_hmac=services.actor_hmac(principal),
        groups=principal.groups,
        model_alias=alias.value,
        history=history,
    )
    events = timed_answer(
        run_chat_answer(
            request=answer,
            ports=services.ports_for(
                principal, request_id=message_id, chat_id=chat, answer_alias=alias
            ),
        ),
        started,
    )
    buffer: Buffer | None = None
    if services.events is not None and services.chats is not None:
        event_buffer = services.events

        async def _append(event: WeaveEvent) -> None:
            # LookupError here means the chat vanished after we opened the stream; drop the
            # buffer silently so the live client still gets its answer (the chat existed when
            # ``add_user_message`` succeeded earlier in this request).
            try:
                await event_buffer.append(who, chat, message_id, _buffered(event))
            except LookupError:
                return

        buffer = _append
    # Stoppable (CH-20, #374) and resumable (CH-51, #378): the pump drives the run's queue and,
    # when a buffer is wired, appends each event for a later Last-Event-ID replay.
    run = _Run(message_id=message_id, requester=who)
    run.task = asyncio.create_task(_pump(run, events, keep, buffer))
    RUNS[message_id] = run
    return StreamingResponse(
        _stream(run),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/api/v1/messages/{mid}:events", operation_id="resumeMessage")
async def resume_message(mid: str, request: Request) -> Response:  # noqa: PLR0911
    """Resume an SSE stream dropped mid-answer (CH-51, #134, #306).

    The client sends the last ``seq`` it saw as the ``Last-Event-ID`` header; the server
    replays buffered events with ``seq > last`` in order, no gaps, within the 5-minute
    replay window. P0 is replay-only: if the answer is still running when the resume
    request arrives, the client gets what has been buffered so far and must call again to
    see more. An unknown id, another user's message, or an expired window all answer 404
    (I-2 — ownership from the session, not the id in the URL).
    """
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    if services is None or services.events is None:
        return problem(503, "chat_unavailable", "Chat is not configured on this server")
    principal = await authenticate(request)  # Keystone's session, or the dev principal (I-2)
    if isinstance(principal, JSONResponse):
        return principal
    try:
        message_id = UUID(mid)
    except ValueError:
        return problem(404, "message_not_found", "No such message")

    last_header = request.headers.get("Last-Event-ID", "")
    try:
        after_seq = int(last_header) if last_header else -1
    except ValueError:
        return problem(400, "invalid_request", "Last-Event-ID must be an integer seq")
    if after_seq < -1:
        return problem(400, "invalid_request", "Last-Event-ID must be a non-negative seq")

    who = services.requester_for(principal)
    buffered = await services.events.replay(who, message_id, after_seq)
    if not buffered:
        return problem(404, "message_not_found", "No such message, or its events have expired")

    async def _replay_frames() -> AsyncIterator[str]:
        for event in buffered:
            data = json.dumps(event.payload, ensure_ascii=False)
            yield f"id: {event.seq}\nevent: {event.event_type}\ndata: {data}\n\n"

    return StreamingResponse(
        _replay_frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


class FeedbackBody(BaseModel):
    """``#/components/schemas/Feedback`` in the chat contract (CH-25/26).

    ``reasons`` is a short list of category codes; the P0 message schema stores one, so only
    the first reason is written and the rest are dropped. The free-text ``note`` is masked by
    Shield before it reaches Vault (I-6), and ``note`` is never logged (I-1).
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    thumb: Literal["up", "down"]
    reasons: list[str] = Field(default_factory=list, max_length=8)
    note: str | None = Field(default=None, max_length=2000)


@router.post("/api/v1/messages/{mid}:feedback", operation_id="submitFeedback")
async def submit_feedback(mid: str, request: Request) -> Response:
    """Thumbs-up/down on an assistant message (CH-25/26, #134).

    The message id in the URL is resolved by Vault, scoped to the caller: a message that
    is not in the caller's chats answers 404 (I-2). Feedback on a user turn also answers 404
    (only an assistant reply has a rating). The optional ``note`` is masked at ingress.
    """
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    if services is None or services.messages is None:
        return problem(503, "chat_unavailable", "Chat is not configured on this server")
    principal = await authenticate(request)  # Keystone's session, or the dev principal (I-2)
    if isinstance(principal, JSONResponse):
        return principal
    try:
        message_id = UUID(mid)
        body = FeedbackBody.model_validate_json(await request.body())
    except (ValueError, ValidationError):
        return problem(400, "invalid_request", "The message id or the feedback is not valid")

    who = services.requester_for(principal)
    stored = await services.messages.find(who, message_id)
    if stored is None or stored.role != "assistant":
        return problem(404, "message_not_found", "No such assistant message")

    note: MaskedText | None = shield.mask(body.note) if body.note is not None else None
    reason = body.reasons[0] if body.reasons else None
    try:
        await services.messages.rate(who, stored.ref, body.thumb, reason, note)
    except (LookupError, ValueError) as exc:  # ValueError: a reason that is not a code
        if isinstance(exc, LookupError):
            status, code, text = 404, "message_not_found", "No such assistant message"
        else:
            status, code, text = 400, "invalid_request", "A feedback reason must be a code"
        return problem(status, code, text)
    return Response(status_code=204)


@router.post("/api/v1/messages/{mid}:stop", operation_id="stopMessage")
async def stop_message(mid: str, request: Request) -> Response:
    """Stop a running answer (CH-20, #134).

    The live stream carries ``message.stopped{reason: "user"}``; the question stays stored
    without a reply. P0 is single-process: the registry lives in this worker, so a stop that
    lands on another worker -- or on a message that already finished -- answers 404.
    """
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    if services is None:
        return problem(503, "chat_unavailable", "Chat is not configured on this server")
    principal = await authenticate(request)  # Keystone's session, or the dev principal (I-2)
    if isinstance(principal, JSONResponse):
        return principal
    try:
        message_id = UUID(mid)
    except ValueError:
        return problem(404, "message_not_found", "No such running message")
    run = RUNS.get(message_id)
    if run is None or run.requester != services.requester_for(principal):
        return problem(404, "message_not_found", "No such running message")
    if not run.stopping:
        run.stopping = True
        if run.task is not None:
            run.task.cancel()
    return Response(status_code=204)
