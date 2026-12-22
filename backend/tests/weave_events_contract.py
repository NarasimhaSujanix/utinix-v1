"""What every `MessageEventBuffer` and `WorkflowStepLog` must do (#306): the fakes and Postgres
run these same scenarios (`tests/unit/test_fake_weave_events.py`, `test_weave_events_store.py`)."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

import pytest

from utinix.vault.ports import (
    BufferedEvent,
    MessageEventBuffer,
    Requester,
    SseEventType,
    WorkflowStepLog,
    WorkflowStepType,
)


@dataclass(frozen=True)
class World:
    """Alice and Bob in one org, Carol in another. Alice has a chat; `age` makes everything
    buffered so far `minutes` older; `delete_chat` soft-deletes a chat as its owner."""

    events: MessageEventBuffer
    steps: WorkflowStepLog
    alice: Requester
    bob: Requester
    carol: Requester
    chat: UUID  # Alice's
    age: Callable[[int], Awaitable[None]]
    delete_chat: Callable[[Requester, UUID], Awaitable[None]]


def ev(
    seq: int, kind: SseEventType = "text.delta", text: str = "Leave is 182 days"
) -> BufferedEvent:
    return BufferedEvent(seq, kind, {"type": kind, "seq": seq, "text": text})


async def buffer(w: World, message: UUID, seqs: range) -> None:
    for seq in seqs:
        assert await w.events.append(w.alice, w.chat, message, ev(seq))


async def replay_resumes_after_last_event_id(w: World) -> None:
    message = uuid.uuid4()
    await buffer(w, message, range(4))
    assert await w.events.replay(w.alice, message) == [ev(s) for s in range(4)]
    assert await w.events.replay(w.alice, message, after_seq=1) == [ev(2), ev(3)]
    assert await w.events.replay(w.alice, message, after_seq=3) == []


async def a_retried_event_is_a_no_op(w: World) -> None:
    message = uuid.uuid4()
    await buffer(w, message, range(1))
    assert not await w.events.append(w.alice, w.chat, message, ev(0, text="changed"))
    assert await w.events.replay(w.alice, message) == [ev(0)]


async def events_are_the_chat_owners_alone(w: World) -> None:
    message = uuid.uuid4()
    await buffer(w, message, range(2))
    for other in (w.bob, w.carol):
        assert await w.events.replay(other, message) == []
        with pytest.raises(LookupError):
            await w.events.append(other, w.chat, uuid.uuid4(), ev(0))


async def a_deleted_chat_has_no_events(w: World) -> None:
    message = uuid.uuid4()
    await buffer(w, message, range(2))
    await w.delete_chat(w.alice, w.chat)
    assert await w.events.replay(w.alice, message) == []
    with pytest.raises(LookupError):
        await w.events.append(w.alice, w.chat, message, ev(5))


async def events_expire_after_five_minutes(w: World) -> None:
    message = uuid.uuid4()
    await buffer(w, message, range(2))
    await w.age(4)
    assert len(await w.events.replay(w.alice, message)) == 2
    await w.age(2)
    assert await w.events.replay(w.alice, message) == []


async def bad_events_are_refused(w: World) -> None:
    message = uuid.uuid4()
    bad = [
        BufferedEvent(-1, "text.delta", {}),
        BufferedEvent(0, "text.changed", {}),  # type: ignore[arg-type]  # reason: untyped caller
        BufferedEvent(0, "text.delta", {"text": "x" * 70000}),
        BufferedEvent(0, "text.delta", {"when": object()}),
    ]
    for event in bad:
        with pytest.raises(ValueError):  # noqa: PT011 - each case has its own message
            await w.events.append(w.alice, w.chat, message, event)
    assert await w.events.replay(w.alice, message) == []


async def a_retried_step_is_a_no_op_and_order_is_kept(w: World) -> None:
    workflow = uuid.uuid4()
    kinds: tuple[WorkflowStepType, ...] = ("classify", "retrieve", "verify")
    for kind in kinds:
        assert await w.steps.record(w.alice, workflow, kind, kind, {"ok": True})
    assert not await w.steps.record(w.alice, workflow, "retrieve", "retrieve", {"ok": False})
    steps = await w.steps.steps(w.alice, workflow)
    assert [(s.step_key, s.step_type, s.payload) for s in steps] == [
        (k, k, {"ok": True}) for k in kinds
    ]
    assert steps[0].created_at <= steps[1].created_at <= steps[2].created_at


async def steps_are_personal(w: World) -> None:
    workflow = uuid.uuid4()
    await w.steps.record(w.alice, workflow, "feedback", "feedback", {"rating": "up"})
    for other in (w.bob, w.carol):
        assert await w.steps.steps(other, workflow) == []


async def bad_steps_are_refused(w: World) -> None:
    workflow = uuid.uuid4()
    for key, kind, payload in (
        ("Has Space", "verify", {}),
        ("", "verify", {}),
        ("ok", "summarise", {}),
        ("ok", "verify", {"blob": "x" * 300000}),
    ):
        with pytest.raises(ValueError):  # noqa: PT011 - each case has its own message
            await w.steps.record(w.alice, workflow, key, kind, payload)  # type: ignore[arg-type]  # reason: untyped caller
    assert await w.steps.steps(w.alice, workflow) == []


SCENARIOS: list[Callable[[World], Awaitable[None]]] = [
    replay_resumes_after_last_event_id,
    a_retried_event_is_a_no_op,
    events_are_the_chat_owners_alone,
    a_deleted_chat_has_no_events,
    events_expire_after_five_minutes,
    bad_events_are_refused,
    a_retried_step_is_a_no_op_and_order_is_kept,
    steps_are_personal,
    bad_steps_are_refused,
]
