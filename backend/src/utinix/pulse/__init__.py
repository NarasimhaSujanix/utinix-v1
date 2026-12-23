"""Logging, metrics and OTel tracing with NO_CONTENT. Logging is configured here and nowhere else.

Owner: Pulse (Lourdu Raju, Indra). See README.md "Layers and owners".

Other layers log constant event names with allowlisted ``extra`` fields, record metrics through
``METRICS``, and open spans with ``span``. Only this package imports OpenTelemetry or
prometheus_client (an import wall enforces it). Call ``configure`` once per process.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider

from utinix.pulse.asgi import TelemetryMiddleware
from utinix.pulse.attributes import ALLOWED_KEYS, clean
from utinix.pulse.logs import configure_logging
from utinix.pulse.metrics import INJECTION_FLAGS, METRICS, Metrics, ModelCall, serve_metrics
from utinix.pulse.tracing import configure_tracing, record_span, span


@dataclass(frozen=True, slots=True)
class PulseSettings:
    """From the environment; every field has a safe local default."""

    service: str
    version: str
    otlp_endpoint: str | None  # e.g. http://127.0.0.1:14318 ; None keeps traces in-process
    log_file: Path | None
    metrics_port: int | None
    sample_ratio: float = 1.0
    level: str = "INFO"

    @classmethod
    def from_env(cls, service: str, version: str) -> PulseSettings:
        env = os.environ
        log_dir = env.get("UTINIX_LOG_DIR")
        port = env.get("UTINIX_METRICS_PORT")
        return cls(
            service=service,
            version=version,
            otlp_endpoint=env.get("UTINIX_OTLP_ENDPOINT") or None,
            log_file=Path(log_dir) / f"{service}.jsonl" if log_dir else None,
            metrics_port=int(port) if port else None,
            sample_ratio=float(env.get("UTINIX_TRACE_SAMPLE", "1.0")),
            level=env.get("UTINIX_LOG_LEVEL", "INFO").upper(),
        )


def configure(settings: PulseSettings) -> None:
    """Set up logs, traces and metrics for this process. Call once, at startup."""
    configure_logging(
        settings.service,
        level=logging.getLevelNamesMapping()[settings.level],
        log_file=settings.log_file,
    )
    exporter = (
        OTLPSpanExporter(endpoint=f"{settings.otlp_endpoint.rstrip('/')}/v1/traces", timeout=5)
        if settings.otlp_endpoint
        else None
    )
    configure_tracing(
        settings.service, settings.version, exporter=exporter, sample_ratio=settings.sample_ratio
    )
    METRICS.build_info.labels(settings.service, settings.version).set(1)
    if settings.metrics_port:
        serve_metrics(settings.metrics_port)
    logging.getLogger("utinix.pulse").info(
        "pulse.configured", extra={"service.name": settings.service}
    )


def flush(timeout_ms: int = 5000) -> None:
    """Send buffered spans before a short-lived process exits."""
    provider = trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        provider.force_flush(timeout_ms)


__all__ = [
    "ALLOWED_KEYS",
    "INJECTION_FLAGS",
    "METRICS",
    "Metrics",
    "ModelCall",
    "PulseSettings",
    "TelemetryMiddleware",
    "clean",
    "configure",
    "flush",
    "record_span",
    "span",
]
