"""Unit tests for the WeaveEvent discriminated union and the EventEmitter."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import jsonschema
import pytest
from pydantic import ValidationError

from utinix.weave.api import RefusalType
from utinix.weave.fakes import FakeClock
from utinix.weave.internal.events import (
    EventEmitter,
    MessageCompleted,
    MessageStarted,
    MessageStopped,
    TextDelta,
)

_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "contracts" / "sse" / "events.schema.json"


def _emitter() -> EventEmitter:
    clock = FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC))
    return EventEmitter(message_id=uuid4(), clock=clock)


def test_emitter_produces_monotonic_seq() -> None:
    emitter = _emitter()
    a = emitter.started(model_alias="reason", assistant_id=None)
    b = emitter.text_delta("Eligible staff ")
    c = emitter.message_completed(outcome="answered", refusal_type=None, usage=None)

    assert (a.seq, b.seq, c.seq) == (0, 1, 2)


def test_emitter_ts_comes_from_clock() -> None:
    start = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    clock = FakeClock(start=start)
    emitter = EventEmitter(message_id=uuid4(), clock=clock)

    a = emitter.started(model_alias="reason", assistant_id=None)
    clock.advance(timedelta(seconds=1))
    b = emitter.text_delta("x")
    clock.advance(timedelta(seconds=1))
    c = emitter.message_completed(outcome="answered", refusal_type=None, usage=None)

    assert (a.ts, b.ts, c.ts) == (
        start,
        start + timedelta(seconds=1),
        start + timedelta(seconds=2),
    )


def test_message_started_round_trips_through_sse_schema() -> None:
    emitter = _emitter()
    event = emitter.started(model_alias="reason", assistant_id="asst_hr")
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    payload = json.loads(event.model_dump_json())

    # oneOf + $ref resolve via the top-level schema's own defs.
    jsonschema.validate(payload, schema)


def test_citation_event_requires_document_metadata() -> None:
    emitter = _emitter()
    with pytest.raises(ValidationError):
        emitter.citation(
            ref=1,
            document_version_id="",  # empty rejected (plan: required field)
            clause_id="§4.1",
            title="HR Policy v3",
            page=4,
            quote="180 days",
        )


def test_message_completed_carries_refusal_type_on_refuse() -> None:
    emitter = _emitter()
    ev = emitter.message_completed(
        outcome="refused", refusal_type=RefusalType.NOT_FOUND, usage=None
    )
    assert isinstance(ev, MessageCompleted)
    assert ev.outcome == "refused"
    assert ev.refusal_type == "not_found"


def test_message_stopped_reason_is_closed_enum() -> None:
    emitter = _emitter()
    ev = emitter.message_stopped(reason="user")
    assert isinstance(ev, MessageStopped)
    with pytest.raises(ValidationError):
        emitter.message_stopped(reason="invalid")  # type: ignore[arg-type]


def test_text_delta_event_shape() -> None:
    emitter = _emitter()
    ev = emitter.text_delta("hello")
    assert isinstance(ev, TextDelta)
    assert ev.text == "hello"


def test_message_started_shape() -> None:
    emitter = _emitter()
    ev = emitter.started(model_alias="reason", assistant_id=None)
    assert isinstance(ev, MessageStarted)
    assert ev.model_alias == "reason"
    assert ev.assistant_id is None
