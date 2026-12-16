"""ASGI middleware: one server span, one metric sample and one log event per HTTP request.

Records the route template (``/api/v1/chat/{id}``), never the path or query string, and joins
a W3C ``traceparent`` from the BFF so one trace spans browser-facing and backend hops.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from opentelemetry import context, propagate
from opentelemetry.trace import SpanKind, Status, StatusCode

from utinix.pulse.metrics import METHODS, METRICS, Metrics
from utinix.pulse.tracing import span

type Scope = MutableMapping[str, Any]
type Message = MutableMapping[str, Any]
type Receive = Callable[[], Awaitable[Message]]
type Send = Callable[[Message], Awaitable[None]]
type ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

_log = logging.getLogger("utinix.pulse.http")


def _route(scope: Scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


class TelemetryMiddleware:
    def __init__(self, app: ASGIApp, metrics: Metrics = METRICS) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        carrier = {
            k.decode("latin-1"): v.decode("latin-1")
            for k, v in scope.get("headers", [])
            if k == b"traceparent"  # tracestate is free text from the client; never read it
        }
        token = context.attach(propagate.extract(carrier))
        status = 500
        start = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        raw_method = str(scope.get("method", "GET"))
        method = raw_method if raw_method in METHODS else "_OTHER"
        try:
            with span("http.request", {"http.request.method": method}, kind=SpanKind.SERVER) as s:
                try:
                    await self.app(scope, receive, send_wrapper)
                finally:
                    route = _route(scope)
                    seconds = time.perf_counter() - start
                    s.update_name(f"{method} {route}")
                    s.set_attribute("http.route", route)
                    s.set_attribute("http.response.status_code", status)
                    if status >= 500:
                        s.set_status(Status(StatusCode.ERROR))
                    self.metrics.http_request(route, method, status, seconds)
                    _log.info(
                        "http.request",
                        extra={
                            "http.route": route,
                            "http.request.method": method,
                            "http.response.status_code": status,
                            "utinix.duration_ms": round(seconds * 1000, 2),
                        },
                    )
        finally:
            context.detach(token)
