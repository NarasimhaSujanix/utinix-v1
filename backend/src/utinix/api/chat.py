"""POST /api/v1/chats/{chat_id}/messages: one grounded answer, streamed as SSE (CH-32).

Contract: ``contracts/openapi/chat.yaml`` (postChatMessage) and
``contracts/sse/events.schema.json``.
Weave decides what is said; this module only checks the caller and the body, runs Weave, and
writes its events to the wire. The question is masked by Shield before Weave, retrieval or a
model sees it (CH-33, I-6), and is never logged (I-1).

Owner: Weave (Madhan).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from utinix.api.auth import authenticate
from utinix.api.wiring import ChatServices
from utinix.shield import api as shield
from utinix.weave import ChatAnswerRequest, WeaveEvent, run_chat_answer
from utinix.weave.internal.events import ErrorEvent, MessageCompleted

_log = logging.getLogger("utinix.api")

router = APIRouter()


class NewMessage(BaseModel):
    """``#/components/schemas/NewMessage`` in the chat contract."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    content: str = Field(min_length=1, max_length=4000)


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


async def _frames(events: AsyncIterator[WeaveEvent]) -> AsyncIterator[str]:
    """Stream Weave events as SSE frames.

    Last line of defence (issue #74): if ``run_chat_answer`` raises after any event has
    been yielded (a typed port error Weave did not know how to catch, or a bug), close
    the stream cleanly with one synthetic ``error`` event followed by
    ``message.completed{refused}`` instead of letting the connection drop silently —
    the UI spins forever on a silent drop. Nothing user-facing beyond ``internal_error``
    reaches the wire; the exception is still logged for Pulse.
    """
    message_id: UUID | None = None
    next_seq = 0
    try:
        async for event in events:
            message_id = event.message_id
            next_seq = event.seq + 1
            if event.type == "message.completed":
                _log.info("api.chat.completed", extra={"utinix.answer.outcome": event.outcome})
            yield sse_frame(event)
    except Exception:
        _log.exception("api.chat.unhandled", extra={"utinix.message_id": str(message_id)})
        if message_id is None:
            # Nothing has been yielded yet; let the ASGI layer turn this into 500.
            raise
        now = datetime.now(UTC)
        yield sse_frame(
            ErrorEvent(seq=next_seq, message_id=message_id, ts=now, code="internal_error")
        )
        yield sse_frame(
            MessageCompleted(seq=next_seq + 1, message_id=message_id, ts=now, outcome="refused")
        )


@router.post("/api/v1/chats/{chat_id}/messages", operation_id="postChatMessage")
async def post_chat_message(chat_id: str, request: Request) -> Response:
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

    message_id = uuid4()
    answer = ChatAnswerRequest(
        message_id=message_id,
        chat_id=chat,
        thread_id=chat,
        query=shield.mask(body.content).value,
        user_hash=services.user_hash(principal),
        actor_hmac=services.actor_hmac(principal),
        groups=principal.groups,
    )
    events = run_chat_answer(
        request=answer, ports=services.ports_for(principal, request_id=message_id)
    )
    return StreamingResponse(
        _frames(events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
