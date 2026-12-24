"""Cortex's bridge to Pulse: every model call becomes a metric sample, a span and a log event.

``CallRecord`` holds numbers and ids only, and Pulse's allowlist checks them again on the way
out, so a prompt or an answer cannot reach telemetry from here.
"""

from __future__ import annotations

import logging

from utinix.cortex.ports import CallRecord
from utinix.pulse import METRICS, Metrics, ModelCall, record_span

_log = logging.getLogger("utinix.cortex")

_OPERATION = {"embed": "embeddings", "rerank": "rerank", "ocr": "ocr", "ocr_lite": "ocr"}


class PulseObserver:
    """Implements ``CallObserver``."""

    def __init__(self, metrics: Metrics = METRICS) -> None:
        self._metrics = metrics

    def record(self, call: CallRecord) -> None:
        self._metrics.model_call(
            ModelCall(
                alias=call.alias,
                outcome=call.outcome,
                seconds=call.latency_ms / 1000,
                first_token_s=None if call.first_token_ms is None else call.first_token_ms / 1000,
                input_tokens=call.prompt_tokens,
                output_tokens=call.completion_tokens,
                items=call.items,
            )
        )
        attrs: dict[str, object] = {
            "gen_ai.operation.name": _OPERATION.get(call.alias, "chat"),
            "gen_ai.request.model": call.model,
            "gen_ai.usage.input_tokens": call.prompt_tokens,
            "gen_ai.usage.output_tokens": call.completion_tokens,
            "utinix.alias": call.alias,
            "utinix.outcome": call.outcome,
            "utinix.items": call.items,
            "utinix.latency_ms": round(call.latency_ms, 2),
            "utinix.first_token_ms": (
                None if call.first_token_ms is None else round(call.first_token_ms, 2)
            ),
        }
        failed = call.outcome not in ("ok", "cancelled")
        record_span(f"model.{call.alias}", duration_ms=call.latency_ms, attrs=attrs, error=failed)
        _log.log(logging.WARNING if failed else logging.DEBUG, "cortex.call", extra=attrs)
