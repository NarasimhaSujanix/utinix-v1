"""Invariant I-1: no user text, name, email or number reaches logs, traces or metrics.

Fake PII is pushed through every path a real request takes: the URL, query, headers, body,
an exception message, a careless log line, and a model answer through Cortex. Then every
exported byte is searched for it.
"""

from __future__ import annotations

import io
import logging

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from prometheus_client import CollectorRegistry, generate_latest

from tests.unit.cortex.conftest import CATALOGUE, chunk, sse
from utinix.api.app import create_app
from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.cortex.ports import ChatAlias, Message
from utinix.pulse import METRICS
from utinix.pulse.asgi import TelemetryMiddleware
from utinix.pulse.attributes import REDACTED, clean
from utinix.pulse.metrics import Metrics, openmetrics_text
from utinix.pulse.tracing import span

CANARIES = ("Ravi Kumar", "1234 5678 9012", "9876543210", "ravi.k@example.com", "CN-77001234")
SENTENCE = (
    f"I am {CANARIES[0]}, Aadhaar {CANARIES[1]}, phone {CANARIES[2]}, "
    f"mail {CANARIES[3]}, consumer {CANARIES[4]}"
)


def _app() -> FastAPI:
    app = create_app()

    @app.post("/canary/{item}")
    async def canary(item: str, request: Request) -> dict[str, str]:
        await request.body()
        logging.getLogger("utinix.test").info(f"echo {item} {SENTENCE}")
        raise ValueError(SENTENCE)

    return app


async def test_no_canary_reaches_any_telemetry(
    spans: InMemorySpanExporter, log_stream: io.StringIO
) -> None:
    app = _app()
    assert any(m.cls is TelemetryMiddleware for m in app.user_middleware)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        r = await client.post(
            f"/canary/{CANARIES[4]}",
            params={"q": SENTENCE},
            headers={"x-user": CANARIES[3]},
            json={"question": SENTENCE},
        )
        assert r.status_code == 500
        assert (await client.get("/api/v1/healthz")).status_code == 200

    def model(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=sse(chunk(SENTENCE), chunk(finish="stop"), chunk(usage=(10, 5))),
            headers={"content-type": "text/event-stream"},
        )

    cortex = VLLMCortex(
        load_catalogue(CATALOGUE), http=httpx.AsyncClient(transport=httpx.MockTransport(model))
    )
    result = await cortex.complete(ChatAlias.REASON, [Message("user", SENTENCE)])
    assert result.text == SENTENCE  # the caller gets the answer; telemetry must not

    logging.getLogger("utinix.test").exception("unit.event", extra={"question": SENTENCE})

    exported = log_stream.getvalue()
    exported += "".join(
        repr((s.name, dict(s.attributes or {}), s.events, s.status.description, s.resource))
        for s in spans.get_finished_spans()
    )
    exported += generate_latest(METRICS.registry).decode()
    exported += openmetrics_text(METRICS)

    assert spans.get_finished_spans(), "expected spans to be exported"
    assert '"event":"http.request"' in exported
    assert 'route="/canary/{item}"' in exported
    for canary in CANARIES:
        i = exported.find(canary)
        assert i < 0, f"{canary!r} leaked into telemetry: ...{exported[max(0, i - 160) : i + 40]!r}"
    # Word fragments only: short digit runs also occur inside latency floats.
    for fragment in ("Aadhaar", "Kumar", "example.com", "CN-77"):
        assert fragment not in exported


@pytest.mark.parametrize("path", ["/api/v1/healthz", "/nope?q=Ravi+Kumar"])
async def test_requests_are_counted_by_route_template(path: str) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://t"
    ) as client:
        await client.get(path)
    text = generate_latest(METRICS.registry).decode()
    assert "Ravi" not in text
    assert 'route="unmatched"' in text or 'route="/api/v1/healthz"' in text


async def test_one_server_span_per_request(spans: InMemorySpanExporter) -> None:
    """FastAPI's native telemetry stays off: Pulse emits exactly one span per request."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://t"
    ) as client:
        await client.get(
            "/api/v1/healthz",
            headers={"traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"},
        )
    (s,) = spans.get_finished_spans()
    assert s.name == "GET /api/v1/healthz"
    assert s.context is not None
    assert format(s.context.trace_id, "032x") == "4bf92f3577b34da6a3ce929d0e0e4736"


# ------------------------------------------------------------------ regressions (review 2026-12-15)
def test_forged_cleaned_marker_in_extra_cannot_skip_the_filter(log_stream: io.StringIO) -> None:
    logging.getLogger("utinix.weave").info(
        "weave.answer",
        extra={"utinix_fields": {"question": SENTENCE}, "_utinix_cleaned": True},
    )
    out = log_stream.getvalue()
    assert "weave.answer" in out
    for fragment in ("Kumar", "1234 5678", "example.com", "CN-77"):
        assert fragment not in out


async def test_tracestate_and_content_span_names_never_leave(spans: InMemorySpanExporter) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://t"
    ) as client:
        await client.get(
            "/api/v1/healthz",
            headers={
                "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
                "tracestate": "vendor=aadhaar-123412341234",
            },
        )
    with span(f"answer for {CANARIES[3]}"):
        pass
    exported = spans.get_finished_spans()
    assert [s.name for s in exported] == ["GET /api/v1/healthz", "redacted"]
    for s in exported:
        assert s.context is not None
        assert len(s.context.trace_state) == 0
        assert "1234" not in str(s.context.trace_state)


def test_long_digit_runs_are_redacted_under_allowed_keys() -> None:
    out = clean({"error.type": "CN-77001234", "utinix.alias": "reason", "utinix.items": 12345678})
    assert out == {"error.type": REDACTED, "utinix.alias": "reason", "utinix.items": 12345678}


def test_error_series_exist_at_zero_before_the_first_error() -> None:
    text = generate_latest(Metrics(CollectorRegistry()).registry).decode()
    assert 'utinix_model_calls_total{alias="reason",outcome="unavailable"} 0.0' in text
    assert 'utinix_answers_total{outcome="refused"} 0.0' in text


async def test_server_error_marks_the_request_span_failed(spans: InMemorySpanExporter) -> None:
    app = create_app()

    @app.get("/boom")
    async def boom() -> JSONResponse:
        return JSONResponse({"error": "x"}, status_code=503)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as client:
        await client.get("/boom")
    (s,) = spans.get_finished_spans()
    assert s.status.status_code is StatusCode.ERROR
