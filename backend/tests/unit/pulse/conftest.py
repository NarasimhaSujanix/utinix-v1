"""One in-memory trace pipeline per test session (OTel allows one global provider)."""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from utinix.pulse.logs import configure_logging
from utinix.pulse.tracing import configure_tracing

_EXPORTER = InMemorySpanExporter()
configure_tracing("utinix-test", "0.0.0", exporter=_EXPORTER, synchronous=True)


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    _EXPORTER.clear()
    yield _EXPORTER
    _EXPORTER.clear()


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    configure_logging("utinix-test", level=logging.DEBUG, stream=stream)
    yield stream
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in saved[0]:
        root.addHandler(h)
    root.setLevel(saved[1])
    logging.getLogger("uvicorn.access").disabled = False
