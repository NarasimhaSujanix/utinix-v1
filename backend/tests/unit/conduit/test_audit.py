from __future__ import annotations

import asyncio
import io
import json
import logging
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from utinix.conduit.fakes import FakeRequestSink
from utinix.conduit.internal.audit import (
    REQUEST_EVENT,
    REQUEST_LOG_FAILED_EVENT,
    log_request,
    user_hmac,
    write_record,
)
from utinix.conduit.ports import GatewayRequestRecord
from utinix.pulse.attributes import ALLOWED_KEYS
from utinix.pulse.logs import configure_logging

KEY = b"k" * 32
CANARY_USER = "ravi.kumar@utility.example"
CANARY_DEPT = "commercial-billing-east"
_BASE = {"ts", "level", "event", "logger", "service", "trace_id", "span_id"}

log = logging.getLogger("utinix.conduit.test")


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    configure_logging("utinix-test", level=logging.INFO, stream=stream)
    yield stream
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in saved[0]:
        root.addHandler(h)
    root.setLevel(saved[1])
    logging.getLogger("uvicorn.access").disabled = False


def lines(stream: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(x) for x in stream.getvalue().splitlines() if x.strip()]


def record(**changes: Any) -> GatewayRequestRecord:
    base = GatewayRequestRecord(
        request_id=uuid4(),
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        route="general",
        alias="reason",
        model="fake-reason",
        user_hmac=user_hmac(KEY, CANARY_USER),
        department=CANARY_DEPT,
        reserved_tokens=1500,
        prompt_tokens=120,
        completion_tokens=340,
        latency_ms=812,
        first_token_ms=80,
        outcome="ok",
    )
    return replace(base, **changes)


def test_hmac_is_stable_keyed_and_not_the_raw_id() -> None:
    digest = user_hmac(KEY, CANARY_USER)
    assert digest == user_hmac(KEY, CANARY_USER)
    assert digest != user_hmac(b"x" * 32, CANARY_USER)
    assert digest != user_hmac(KEY, "someone.else")
    assert CANARY_USER not in digest
    assert len(digest) == 64
    int(digest, 16)


def test_log_request_emits_only_allowlisted_numbers_and_enums(log_stream: io.StringIO) -> None:
    log_request(log, record(), retry_after_s=3)
    (rec,) = lines(log_stream)
    assert rec["event"] == REQUEST_EVENT
    assert set(rec) - _BASE <= ALLOWED_KEYS
    assert rec["utinix.alias"] == "reason"
    assert rec["utinix.outcome"] == "ok"
    assert rec["utinix.latency_ms"] == 812
    assert rec["utinix.first_token_ms"] == 80
    assert rec["gen_ai.usage.input_tokens"] == 120
    assert rec["gen_ai.usage.output_tokens"] == 340
    assert rec["gen_ai.request.model"] == "fake-reason"
    assert rec["utinix.retry_after_s"] == 3


def test_log_request_never_carries_user_or_department(log_stream: io.StringIO) -> None:
    rec = record()
    log_request(log, rec)
    text = log_stream.getvalue()
    assert CANARY_USER not in text
    assert CANARY_DEPT not in text
    assert rec.user_hmac not in text


def test_log_request_omits_absent_values(log_stream: io.StringIO) -> None:
    log_request(log, record(model=None, first_token_ms=None, outcome="rate_limited"))
    (rec,) = lines(log_stream)
    assert "gen_ai.request.model" not in rec
    assert "utinix.first_token_ms" not in rec
    assert "utinix.retry_after_s" not in rec
    assert rec["utinix.outcome"] == "rate_limited"


async def test_write_record_success() -> None:
    sink = FakeRequestSink()
    rec = record()
    assert await write_record(sink, rec, log) is True
    assert sink.records == [rec]


async def test_broken_sink_returns_false_and_logs_type_only(log_stream: io.StringIO) -> None:
    sink = FakeRequestSink(broken=True)
    assert await write_record(sink, record(), log) is False
    (rec,) = lines(log_stream)
    assert rec["event"] == REQUEST_LOG_FAILED_EVENT
    assert rec["level"] == "error"
    assert rec["error.type"] == "ConnectionError"
    assert rec["utinix.alias"] == "reason"
    assert "store down" not in log_stream.getvalue()


class _CancelledSink:
    async def write(self, record: GatewayRequestRecord) -> None:
        del record
        raise asyncio.CancelledError


async def test_cancellation_propagates() -> None:
    with pytest.raises(asyncio.CancelledError):
        await write_record(_CancelledSink(), record(), log)
