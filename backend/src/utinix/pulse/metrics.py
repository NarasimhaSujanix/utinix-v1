"""Prometheus metrics: closed label sets, exemplars linking to traces, served on a private port."""

from __future__ import annotations

from collections import Counter as Counter_
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, start_http_server
from prometheus_client.openmetrics import exposition

from utinix.pulse.attributes import label
from utinix.pulse.tracing import current_ids

# claude: answers written by an outside model (ADR 0030); counted under its own name so Grafana
# shows exactly how many calls and tokens left the premises.
ALIASES = frozenset({"reason", "draft", "swift", "claude", "embed", "rerank", "ocr", "ocr_lite"})
OUTCOMES = frozenset(
    {"ok", "timeout", "overloaded", "unavailable", "bad_output", "cancelled", "refused", "error"}
)
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
ANSWER_OUTCOMES = frozenset({"answered", "partial", "refused", "stopped", "error"})
CITATION_RESULTS = frozenset({"verified", "failed"})
SIEM_FAILURES = frozenset({"unreachable", "tls", "store", "error"})
PARSERS = frozenset({"docling", "pypdf", "docx", "other"})
PARSE_OUTCOMES = frozenset(
    {"ok", "failed", "timeout", "memory_cap", "crashed", "bad_reply", "unavailable"}
)
RESTART_CAUSES = frozenset({"timeout", "memory_cap", "crashed", "bad_reply", "recycle"})
SANDBOXES = frozenset({"light", "heavy", "ocr"})
QUALITY_FINDINGS = frozenset(
    {
        "page_without_text",
        "low_ocr_confidence",
        "ocr_page_read",
        "ocr_page_empty",
        "digit_mismatch_held",
        "second_opinion_missed",
        "read_report_lost",
        "picture_read",
        "picture_without_text",
        "picture_unread",
        "picture_skipped",
        "picture_not_sent",
        "short_chunk",
        "long_chunk",
        "dropped_element",
        "dropped_box",
        "redaction",
    }
)
# The one list of injection flag slugs. Lens screens with these and stores only these; a test
# in tests/unit/lens asserts every slug the screener can emit is a member.
INJECTION_FLAGS = frozenset(
    {
        "instruction_override",
        "superseded_instructions",
        "role_reassignment",
        "instruction_exfiltration",
    }
)

SEARCH_STAGES = frozenset({"embed", "knowledge", "chat_files", "rerank", "total"})
STORES = frozenset({"seaweedfs", "local"})
STORE_OPS = frozenset({"put", "get"})
FILE_FLOWS = frozenset({"lens", "normal"})
CHAT_FILE_OUTCOMES = frozenset({"ready", "failed", "quarantined", "released"})
# Lanes whose question may fall back to the chat's own file when the utility's documents have
# nothing (ADR 0035, amendment of 30 Dec).
USER_FILE_FALLBACK_LANES = frozenset({"policy", "draft"})
# I-4 fail-closed lane-promotion guard (#512): a mis-routed OUT_OF_SCOPE question whose policy
# retrieval exceeds the sufficiency threshold is answered as POLICY instead of refused. Today
# only ``out_of_scope → policy`` is defined; the labels stay open for future promotions
# (``out_of_scope → draft`` or ``chit_chat → policy``).
LANE_PROMOTED_FROM = frozenset({"out_of_scope"})
LANE_PROMOTED_TO = frozenset({"policy"})

_LATENCY = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.5, 5.0, 10.0, 30.0, 60.0)
_PARSE = (0.05, 0.25, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 900.0)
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
        self._restart_counts: Counter_[str] = Counter_()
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
        self.audit_outbox_rows = Counter(
            "utinix_audit_outbox_rows",
            "Admin decisions taken from the outbox: recorded in the audit trail, or refused",
            ["result"],
            registry=r,
        )
        self.audit_outbox_waiting = Gauge(
            "utinix_audit_outbox_waiting", "Admin decisions not in the audit trail yet", registry=r
        )
        self.audit_outbox_oldest = Gauge(
            "utinix_audit_outbox_oldest_seconds",
            "Age of the oldest admin decision not in the audit trail yet",
            registry=r,
        )
        self.siem_rows_sent = Counter(
            "utinix_siem_rows_sent", "Audit rows sent to the SIEM", registry=r
        )
        self.siem_failures = Counter(
            "utinix_siem_send_failures", "Failed SIEM sends by reason", ["reason"], registry=r
        )
        self.siem_lag_rows = Gauge(
            "utinix_siem_lag_rows", "Audit rows not yet sent to the SIEM, all orgs", registry=r
        )
        self.siem_last_success = Gauge(
            "utinix_siem_last_success_timestamp_seconds",
            "When the SIEM last accepted a batch (Unix time)",
            registry=r,
        )
        for reason in SIEM_FAILURES:
            self.siem_failures.labels(reason)
        self.lens_parses = Counter(
            "utinix_lens_parse",
            "Document parses by parser and outcome",
            ["parser", "outcome"],
            registry=r,
        )
        self.lens_parse_duration = Histogram(
            "utinix_lens_parse_seconds",
            "Document parse duration",
            ["parser", "outcome"],
            buckets=_PARSE,
            registry=r,
        )
        self.lens_ocr_pages = Counter(
            "utinix_lens_pages_needing_ocr", "Pages that need OCR (scanned or garbled)", registry=r
        )
        self.lens_restarts = Counter(
            "utinix_lens_sandbox_restarts",
            "Parser sandbox restarts by cause",
            ["cause"],
            registry=r,
        )
        self.lens_sandbox_restarts = Counter(
            "utinix_lens_sandbox_restarts_by_sandbox",
            "Parser sandbox restarts by sandbox and cause",
            ["sandbox", "cause"],
            registry=r,
        )
        self.lens_quality = Counter(
            "utinix_lens_quality_findings",
            "Extraction quality findings, counts only",
            ["finding"],
            registry=r,
        )
        self.lens_injection = Counter(
            "utinix_lens_injection_flags",
            "Chunks flagged by the injection screen, by flag",
            ["flag"],
            registry=r,
        )
        # Speed (MD review, 28 Dec): how long an answer, a search and a file take.
        self.answer_first_text = Histogram(
            "utinix_answer_first_text_seconds",
            "Question received to the first answer text on the wire",
            buckets=_FIRST_TOKEN,
            registry=r,
        )
        self.answer_duration = Histogram(
            "utinix_answer_seconds",
            "Question received to the answer's last event",
            ["outcome"],
            buckets=_LATENCY,
            registry=r,
        )
        self.search_duration = Histogram(
            "utinix_search_seconds",
            "Document search by stage (embed, knowledge, chat_files, rerank, total)",
            ["stage"],
            buckets=_LATENCY,
            registry=r,
        )
        self.store_duration = Histogram(
            "utinix_file_store_seconds",
            "Object store put and get by store",
            ["store", "op"],
            buckets=_LATENCY,
            registry=r,
        )
        self.chat_files = Counter(
            "utinix_chat_files", "Chat files read by Lens, by outcome", ["outcome"], registry=r
        )
        self.chat_file_read = Histogram(
            "utinix_chat_file_read_seconds",
            "Lens reading one chat file (fetch, read, embed, store)",
            ["outcome"],
            buckets=_PARSE,
            registry=r,
        )
        self.chat_file_ready = Histogram(
            "utinix_chat_file_ready_seconds",
            "File attached to file usable in answers (scan and queue wait included)",
            buckets=_PARSE,
            registry=r,
        )
        self.user_file_fallbacks = Counter(
            "utinix_user_file_fallbacks",
            "Questions answered from the chat's own file after the utility's documents had "
            "nothing, by lane (counts only)",
            ["lane"],
            registry=r,
        )
        self.lane_promoted = Counter(
            "utinix_weave_lane_promoted",
            "Questions the I-4 fail-closed guard promoted to a grounded lane (#512)",
            ["from_lane", "to_lane"],
            registry=r,
        )
        self.file_flow = Gauge(
            "utinix_file_flow_info",
            "The file flow and object store this process runs with (value 1)",
            ["flow", "store"],
            registry=r,
        )
        # Create every closed-set series at 0 up front. Otherwise an error series is born at 1,
        # rate() never sees that first error, and "no errors" reads as "no data".
        for alias in ALIASES:
            for outcome in OUTCOMES:
                self.model_calls.labels(alias, outcome)
        for outcome in ANSWER_OUTCOMES:
            self.answers.labels(outcome)
            self.answer_duration.labels(outcome)
        self._zero_speed()
        for result in CITATION_RESULTS:
            self.citations.labels(result)
        for parser in PARSERS:
            for outcome in PARSE_OUTCOMES:
                self.lens_parses.labels(parser, outcome)
                self.lens_parse_duration.labels(parser, outcome)
        self.lens_ocr_pages.inc(0)
        for cause in RESTART_CAUSES:
            self.lens_restarts.labels(cause)
            for sandbox in SANDBOXES:
                self.lens_sandbox_restarts.labels(sandbox, cause)
        for finding in QUALITY_FINDINGS:
            self.lens_quality.labels(finding)
        for flag in INJECTION_FLAGS:
            self.lens_injection.labels(flag)

    def _zero_speed(self) -> None:
        for stage in SEARCH_STAGES:
            self.search_duration.labels(stage)
        for store in STORES:
            for op in STORE_OPS:
                self.store_duration.labels(store, op)
        for outcome in CHAT_FILE_OUTCOMES:
            self.chat_files.labels(outcome)
            self.chat_file_read.labels(outcome)
        for lane in USER_FILE_FALLBACK_LANES:
            self.user_file_fallbacks.labels(lane)
        for from_lane in LANE_PROMOTED_FROM:
            for to_lane in LANE_PROMOTED_TO:
                self.lane_promoted.labels(from_lane, to_lane)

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

    def answer_timing(
        self, outcome: str, seconds: float, first_text_s: float | None = None
    ) -> None:
        """One answer: counted by outcome, timed in full and to its first text."""
        o = label(outcome, ANSWER_OUTCOMES)
        self.answers.labels(o).inc()
        ex = _exemplar()
        self.answer_duration.labels(o).observe(seconds, exemplar=ex)
        if first_text_s is not None:
            self.answer_first_text.observe(first_text_s, exemplar=ex)

    def search_stage(self, stage: str, seconds: float) -> None:
        self.search_duration.labels(label(stage, SEARCH_STAGES)).observe(
            seconds, exemplar=_exemplar()
        )

    def store_op(self, store: str, op: str, seconds: float) -> None:
        self.store_duration.labels(label(store, STORES), label(op, STORE_OPS)).observe(seconds)

    def chat_file(self, outcome: str, seconds: float, ready_after_s: float | None = None) -> None:
        o = label(outcome, CHAT_FILE_OUTCOMES)
        self.chat_files.labels(o).inc()
        self.chat_file_read.labels(o).observe(seconds)
        if ready_after_s is not None:
            self.chat_file_ready.observe(ready_after_s)

    def user_file_fallback(self, lane: str) -> None:
        """A question in ``lane`` that took the chat's own file after the documents had nothing."""
        self.user_file_fallbacks.labels(label(lane, USER_FILE_FALLBACK_LANES)).inc()

    def lane_promoted_hit(self, from_lane: str, to_lane: str) -> None:
        """The I-4 fail-closed guard moved a question from ``from_lane`` to ``to_lane`` (#512)."""
        self.lane_promoted.labels(
            label(from_lane, LANE_PROMOTED_FROM), label(to_lane, LANE_PROMOTED_TO)
        ).inc()

    def file_flow_info(self, flow: str, store: str) -> None:
        self.file_flow.labels(label(flow, FILE_FLOWS), label(store, STORES)).set(1)

    def citation_check(self, result: str) -> None:
        self.citations.labels(label(result, CITATION_RESULTS)).inc()

    def audit_outbox_row(self, *, recorded: bool) -> None:
        self.audit_outbox_rows.labels("recorded" if recorded else "refused").inc()

    def audit_outbox_state(self, waiting: int, oldest_seconds: float) -> None:
        self.audit_outbox_waiting.set(waiting)
        self.audit_outbox_oldest.set(oldest_seconds)

    def siem_sent(self, rows: int, *, at: float) -> None:
        self.siem_rows_sent.inc(rows)
        self.siem_last_success.set(at)

    def siem_lag(self, rows: int) -> None:
        self.siem_lag_rows.set(rows)

    def siem_failure(self, reason: str) -> None:
        self.siem_failures.labels(label(reason, SIEM_FAILURES)).inc()

    def lens_parse(self, parser: str, outcome: str, seconds: float) -> None:
        p, o = label(parser, PARSERS), label(outcome, PARSE_OUTCOMES)
        self.lens_parses.labels(p, o).inc()
        self.lens_parse_duration.labels(p, o).observe(seconds, exemplar=_exemplar())

    def lens_pages_needing_ocr(self, count: int) -> None:
        self.lens_ocr_pages.inc(count)

    def lens_sandbox_restart(self, cause: str, sandbox: str | None = None) -> None:
        c = label(cause, RESTART_CAUSES)
        self.lens_restarts.labels(c).inc()
        if sandbox is not None:
            sb = label(sandbox, SANDBOXES)
            self.lens_sandbox_restarts.labels(sb, c).inc()
            self._restart_counts[f"{sb}.{c}"] += 1

    def lens_quality_finding(self, finding: str, count: int = 1) -> None:
        self.lens_quality.labels(label(finding, QUALITY_FINDINGS)).inc(count)

    def lens_injection_flag(self, flag: str, count: int = 1) -> None:
        self.lens_injection.labels(label(flag, INJECTION_FLAGS)).inc(count)

    def lens_restart_summary(self) -> dict[str, int]:
        """Restarts per ``sandbox.cause`` with a non-zero count (closed labels, counts only)."""
        return dict(sorted(self._restart_counts.items()))


METRICS = Metrics()


def serve_metrics(port: int, *, addr: str = "127.0.0.1", metrics: Metrics = METRICS) -> None:
    """Expose /metrics on a private port, never the public API. OpenMetrics carries exemplars."""
    start_http_server(port, addr=addr, registry=metrics.registry)


def openmetrics_text(metrics: Metrics = METRICS) -> str:
    """The OpenMetrics exposition (with exemplars), as served to Prometheus."""
    render = cast("Callable[[CollectorRegistry], bytes]", exposition.generate_latest)  # pyright: ignore[reportUnknownMemberType] - untyped module in prometheus_client
    return render(metrics.registry).decode()
