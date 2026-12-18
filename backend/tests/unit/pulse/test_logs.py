from __future__ import annotations

import io
import json
import logging
from typing import Any

from utinix.pulse.tracing import span

log = logging.getLogger("utinix.test")


def lines(stream: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(x) for x in stream.getvalue().splitlines() if x.strip()]


def test_constant_event_with_allowlisted_fields(log_stream: io.StringIO) -> None:
    log.info("cortex.call", extra={"utinix.alias": "reason", "question": "secret"})
    (rec,) = lines(log_stream)
    assert rec["event"] == "cortex.call"
    assert rec["utinix.alias"] == "reason"
    assert "question" not in rec
    assert rec["level"] == "info"
    assert rec["service"] == "utinix-test"


def test_formatted_messages_are_redacted(log_stream: io.StringIO) -> None:
    name = "Ravi Kumar"
    log.info(f"user {name} asked")
    log.info("user %s asked", name)
    recs = lines(log_stream)
    assert [r["event"] for r in recs] == ["log.redacted", "log.redacted"]
    assert name not in log_stream.getvalue()


def test_exception_logs_type_and_frames_not_message(log_stream: io.StringIO) -> None:
    try:
        raise ValueError("Aadhaar 1234 5678 9012")
    except ValueError:
        log.exception("weave.failed")
    (rec,) = lines(log_stream)
    assert rec["error.type"] == "ValueError"
    assert "test_logs.py" in rec["exception.frames"]
    assert "1234" not in log_stream.getvalue()


def test_logs_carry_trace_ids_inside_a_span(log_stream: io.StringIO) -> None:
    with span("unit.work"):
        log.info("unit.event")
    (rec,) = lines(log_stream)
    assert len(rec["trace_id"]) == 32
    assert len(rec["span_id"]) == 16


def test_fields_survive_multiple_handlers(log_stream: io.StringIO) -> None:
    second = io.StringIO()
    handler = logging.StreamHandler(second)
    root = logging.getLogger()
    first = root.handlers[0]
    for f in first.filters:
        handler.addFilter(f)
    handler.setFormatter(first.formatter)
    root.addHandler(handler)
    try:
        log.info("unit.event", extra={"utinix.alias": "draft"})
    finally:
        root.removeHandler(handler)
    assert lines(log_stream)[0]["utinix.alias"] == "draft"
    assert json.loads(second.getvalue())["utinix.alias"] == "draft"


def test_uvicorn_lifecycle_lines_get_constant_names(log_stream: io.StringIO) -> None:
    server = logging.getLogger("uvicorn.error")
    server.info("Started server process [%d]", 4242)
    server.info("Uvicorn running on %s://%s:%d (Press CTRL+C to quit)", "http", "127.0.0.1", 8000)
    server.info("Application startup complete.")
    server.info("Shutting down")
    events = [r["event"] for r in lines(log_stream)]
    assert events == [
        "uvicorn.process.started",
        "uvicorn.listening",
        "uvicorn.startup.complete",
        "uvicorn.shutdown.started",
    ]
    assert "4242" not in log_stream.getvalue()
    assert "127.0.0.1" not in log_stream.getvalue()


def test_other_uvicorn_lines_and_other_loggers_stay_redacted(log_stream: io.StringIO) -> None:
    logging.getLogger("uvicorn.error").error("Error loading ASGI app. %s", "boom")
    log.info("Application startup complete.")  # the template, but not from uvicorn
    assert [r["event"] for r in lines(log_stream)] == ["log.redacted", "log.redacted"]
