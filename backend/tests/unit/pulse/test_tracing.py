from __future__ import annotations

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from utinix.pulse.tracing import current_ids, record_span, span, tracer


def test_exported_spans_keep_only_allowlisted_attributes(spans: InMemorySpanExporter) -> None:
    with tracer().start_as_current_span("raw") as s:
        s.set_attribute("utinix.alias", "reason")
        s.set_attribute("http.url", "/api/v1/chat?q=my+bill")
        s.add_event("prompt", {"text": "secret"})
    (out,) = spans.get_finished_spans()
    assert dict(out.attributes or {}) == {"utinix.alias": "reason"}
    assert out.events == ()


def test_span_failure_records_type_not_message(spans: InMemorySpanExporter) -> None:
    with pytest.raises(RuntimeError), span("unit.work"):
        raise RuntimeError("Ravi Kumar")
    (out,) = spans.get_finished_spans()
    assert out.status.status_code is StatusCode.ERROR
    assert out.status.description is None
    assert (out.attributes or {})["error.type"] == "RuntimeError"


def test_record_span_is_a_child_with_duration(spans: InMemorySpanExporter) -> None:
    with span("parent"):
        parent = current_ids()
        record_span("model.reason", duration_ms=250, attrs={"utinix.alias": "reason"})
    child, root = spans.get_finished_spans()
    assert parent is not None
    assert child.parent is not None
    assert format(child.parent.span_id, "016x") == parent[1]
    assert child.end_time is not None
    assert child.start_time is not None
    assert child.end_time - child.start_time == 250_000_000
    assert root.name == "parent"
