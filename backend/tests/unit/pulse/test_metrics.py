from __future__ import annotations

from prometheus_client import generate_latest

from utinix.pulse.metrics import Metrics, ModelCall, openmetrics_text
from utinix.pulse.tracing import span


def test_model_call_metrics_and_closed_labels() -> None:
    m = Metrics()
    m.model_call(
        ModelCall(
            alias="reason",
            outcome="ok",
            seconds=0.24,
            first_token_s=0.08,
            input_tokens=100,
            output_tokens=20,
        )
    )
    m.model_call(ModelCall(alias="ravi@example.com", outcome="weird", seconds=1.0))
    text = generate_latest(m.registry).decode()
    assert 'utinix_model_calls_total{alias="reason",outcome="ok"} 1.0' in text
    assert 'utinix_model_calls_total{alias="other",outcome="other"} 1.0' in text
    assert 'utinix_model_tokens_total{alias="reason",direction="output"} 20.0' in text
    assert "ravi" not in text


def test_exemplars_link_to_the_current_trace() -> None:
    m = Metrics()
    with span("http.request"):
        m.http_request("/api/v1/healthz", "GET", 200, 0.01)
    text = openmetrics_text(m)
    assert '# {trace_id="' in text


def test_http_status_is_bucketed_by_class() -> None:
    m = Metrics()
    m.http_request("/api/v1/healthz", "BREW", 418, 0.01)
    text = generate_latest(m.registry).decode()
    assert 'route="/api/v1/healthz",status_class="4xx"' in text
    assert 'method="other"' in text


def test_lens_series_exist_at_zero() -> None:
    m = Metrics()
    text = generate_latest(m.registry).decode()
    assert 'utinix_lens_parse_total{outcome="memory_cap",parser="docling"} 0.0' in text
    assert 'utinix_lens_parse_total{outcome="unavailable",parser="other"} 0.0' in text
    assert 'utinix_lens_parse_seconds_count{outcome="ok",parser="pypdf"} 0.0' in text
    assert "utinix_lens_pages_needing_ocr_total 0.0" in text
    for cause in ("timeout", "memory_cap", "crashed", "bad_reply", "recycle"):
        assert f'utinix_lens_sandbox_restarts_total{{cause="{cause}"}} 0.0' in text


def test_unknown_parser_label_is_other() -> None:
    m = Metrics()
    m.lens_parse("report-for-ravi.pdf", "ok", 0.5)
    m.lens_sandbox_restart("ravi@example.com")
    text = generate_latest(m.registry).decode()
    assert 'utinix_lens_parse_total{outcome="ok",parser="other"} 1.0' in text
    assert 'utinix_lens_sandbox_restarts_total{cause="other"} 1.0' in text
    assert "ravi" not in text


def test_claude_calls_are_counted_under_their_own_alias() -> None:
    """ADR 0030: Grafana must show how many calls and tokens went to the outside model."""
    m = Metrics()
    m.model_call(
        ModelCall(alias="claude", outcome="ok", seconds=2.0, input_tokens=900, output_tokens=120)
    )
    text = generate_latest(m.registry).decode()
    assert 'utinix_model_calls_total{alias="claude",outcome="ok"} 1.0' in text
    assert 'alias="other"' not in text
