"""Prometheus metrics: closed label sets, exemplars linking to traces, served on a private port."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, start_http_server
from prometheus_client.openmetrics import exposition

from utinix.pulse.attributes import label
from utinix.pulse.tracing import current_ids

ALIASES = frozenset({"reason", "draft", "swift", "embed", "rerank"})
OUTCOMES = frozenset(
    {"ok", "timeout", "overloaded", "unavailable", "bad_output", "cancelled", "error"}
)
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
ANSWER_OUTCOMES = frozenset({"answered", "refused", "error"})
CITATION_RESULTS = frozenset({"verified", "failed"})

_LATENCY = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.5, 5.0, 10.0, 30.0, 60.0)
_FIRST_TOKEN = (0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0, 30.0, 120.0)


@dataclass(frozen=True, slots=True)
class ModelCall:
    alias: str
    outcome: str
    seconds: float
    first_token_s: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    items: int = 0


def _exemplar() -> dict[str, str] | None:
    ids = current_ids()
    return {"trace_id": ids[0]} if ids else None


class Metrics:
    """All Utinix metrics on one registry. Tests build their own; the app uses ``METRICS``."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry or CollectorRegistry()
        r = self.registry
        self.build_info = Gauge(
            "utinix_build_info", "Build and service", ["service", "version"], registry=r
        )
        self.http_requests = Counter(
            "utinix_http_requests", "HTTP requests", ["route", "method", "status_class"], registry=r
        )
        self.http_duration = Histogram(
            "utinix_http_request_duration_seconds",
            "HTTP request duration",
            ["route", "method"],
            buckets=_LATENCY,
            registry=r,
        )
        self.model_calls = Counter(
            "utinix_model_calls",
            "Model calls by alias and outcome",
            ["alias", "outcome"],
            registry=r,
        )
        self.model_duration = Histogram(
            "utinix_model_call_duration_seconds",
            "Whole model call",
            ["alias"],
            buckets=_LATENCY,
            registry=r,
        )
        self.model_first_token = Histogram(
            "utinix_model_first_token_seconds",
            "Time to first visible token",
            ["alias"],
            buckets=_FIRST_TOKEN,
            registry=r,
        )
        self.model_tokens = Counter(
            "utinix_model_tokens", "Tokens by direction", ["alias", "direction"], registry=r
        )
        self.model_items = Counter(
            "utinix_model_items", "Texts embedded or passages reranked", ["alias"], registry=r
        )
        self.answers = Counter(
            "utinix_answers", "Answers by outcome (I-4 refusals included)", ["outcome"], registry=r
        )
        self.citations = Counter(
            "utinix_citation_checks", "Quote verification results", ["result"], registry=r
        )
        # Create every closed-set series at 0 up front. Otherwise an error series is born at 1,
        # rate() never sees that first error, and "no errors" reads as "no data".
        for alias in ALIASES:
            for outcome in OUTCOMES:
                self.model_calls.labels(alias, outcome)
        for outcome in ANSWER_OUTCOMES:
            self.answers.labels(outcome)
        for result in CITATION_RESULTS:
            self.citations.labels(result)

    def http_request(self, route: str, method: str, status: int, seconds: float) -> None:
        r, m = label(route), label(method, METHODS)
        self.http_requests.labels(r, m, f"{status // 100}xx").inc()
        self.http_duration.labels(r, m).observe(seconds, exemplar=_exemplar())

    def model_call(self, call: ModelCall) -> None:
        a = label(call.alias, ALIASES)
        self.model_calls.labels(a, label(call.outcome, OUTCOMES)).inc()
        ex = _exemplar()
        self.model_duration.labels(a).observe(call.seconds, exemplar=ex)
        if call.first_token_s is not None:
            self.model_first_token.labels(a).observe(call.first_token_s, exemplar=ex)
        if call.input_tokens:
            self.model_tokens.labels(a, "input").inc(call.input_tokens)
        if call.output_tokens:
            self.model_tokens.labels(a, "output").inc(call.output_tokens)
        if call.items:
            self.model_items.labels(a).inc(call.items)

    def answer(self, outcome: str) -> None:
        self.answers.labels(label(outcome, ANSWER_OUTCOMES)).inc()

    def citation_check(self, result: str) -> None:
        self.citations.labels(label(result, CITATION_RESULTS)).inc()


METRICS = Metrics()


def serve_metrics(port: int, *, addr: str = "127.0.0.1", metrics: Metrics = METRICS) -> None:
    """Expose /metrics on a private port, never the public API. OpenMetrics carries exemplars."""
    start_http_server(port, addr=addr, registry=metrics.registry)


def openmetrics_text(metrics: Metrics = METRICS) -> str:
    """The OpenMetrics exposition (with exemplars), as served to Prometheus."""
    render = cast("Callable[[CollectorRegistry], bytes]", exposition.generate_latest)  # pyright: ignore[reportUnknownMemberType] - untyped module in prometheus_client
    return render(metrics.registry).decode()
