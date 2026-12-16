"""OpenTelemetry tracing with no content: allowlisted attributes, no events, no status text."""

from __future__ import annotations

import re
import time
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import (
    Span,
    SpanContext,
    SpanKind,
    Status,
    StatusCode,
    TraceState,
)

from utinix.pulse.attributes import REDACTED, clean

# Span names are constants ("model.reason") or "METHOD /route/{template}"; anything else is
# treated as content and replaced.
_SPAN_NAME = re.compile(r"^(?:[A-Z_]{1,10} )?[A-Za-z0-9_.:/{}\-]{1,100}$")
_LONG_DIGITS = re.compile(r"\d{6,}")

_TRACER_NAME = "utinix"


class AllowlistSpanExporter(SpanExporter):
    """Rebuilds every span with only allowlisted attributes before it leaves the process.

    Events are dropped (exception events carry messages), status descriptions are dropped
    (they carry exception text), links lose their attributes.
    """

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._inner.export([_scrub(s) for s in spans])

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis)


def _safe_name(name: str) -> str:
    ok = _SPAN_NAME.fullmatch(name) and not _LONG_DIGITS.search(name)
    return name if ok else REDACTED


def _no_state(ctx: SpanContext | None) -> SpanContext | None:
    """Same ids, empty tracestate: the header is client-supplied free text."""
    if ctx is None:
        return None
    return SpanContext(ctx.trace_id, ctx.span_id, ctx.is_remote, ctx.trace_flags, TraceState())


def _scrub(span: ReadableSpan) -> ReadableSpan:
    return ReadableSpan(
        name=_safe_name(span.name),
        context=_no_state(span.context),
        parent=_no_state(span.parent),
        resource=span.resource,
        attributes=clean(dict(span.attributes or {})),
        events=(),
        links=(),
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def configure_tracing(
    service: str,
    version: str,
    *,
    exporter: SpanExporter | None,
    sample_ratio: float = 1.0,
    synchronous: bool = False,
) -> TracerProvider:
    provider = TracerProvider(
        resource=Resource.create({"service.name": service, "service.version": version}),
        sampler=ParentBased(TraceIdRatioBased(sample_ratio)),
    )
    if exporter is not None:
        wrapped = AllowlistSpanExporter(exporter)
        processor = SimpleSpanProcessor(wrapped) if synchronous else BatchSpanProcessor(wrapped)
        provider.add_span_processor(processor)
    trace.set_tracer_provider(provider)
    return provider


def tracer(provider: trace.TracerProvider | None = None) -> trace.Tracer:
    return (provider or trace.get_tracer_provider()).get_tracer(_TRACER_NAME)


@contextmanager
def span(
    name: str, attrs: Mapping[str, object] | None = None, *, kind: SpanKind = SpanKind.INTERNAL
) -> Generator[Span]:
    """A current span with allowlisted attributes. Exceptions mark it failed by type only."""
    with tracer().start_as_current_span(
        name,
        kind=kind,
        attributes=clean(attrs or {}),
        record_exception=False,
        set_status_on_exception=False,
    ) as s:
        try:
            yield s
        except BaseException as exc:
            s.set_attribute("error.type", type(exc).__name__)
            s.set_status(Status(StatusCode.ERROR))
            raise


def record_span(
    name: str,
    *,
    duration_ms: float,
    attrs: Mapping[str, object],
    error: bool = False,
    kind: SpanKind = SpanKind.CLIENT,
) -> None:
    """Record a finished operation as a child of the current span, after the fact.

    Used where wrapping the work in a context manager is unsafe, such as async generators that
    may be closed in another context.
    """
    end = time.time_ns()
    start = end - int(duration_ms * 1_000_000)
    s = tracer().start_span(name, kind=kind, attributes=clean(attrs), start_time=start)
    if error:
        s.set_status(Status(StatusCode.ERROR))
    s.end(end_time=end)


def current_ids() -> tuple[str, str] | None:
    """(trace_id, span_id) of the current sampled span, as hex, for logs and exemplars."""
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")
