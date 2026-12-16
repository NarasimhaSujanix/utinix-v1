"""Smoke and latency check through the real client: ``make forge-smoke``.

Point it at running servers with ``UTINIX_CORTEX_URL_<SERVER>`` (deploy/cortex/run-local.sh
sets them). Every alias is exercised the way production uses it, including a structured file
draft, and the numbers that matter for "milliseconds matter" are printed: p50/p95 per call,
first-token time and decode speed. Prompts here are synthetic; nothing personal is sent.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from collections.abc import Awaitable, Callable
from typing import Any

from utinix import __version__
from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.cortex.errors import CortexError
from utinix.cortex.ports import CallRecord, ChatAlias, Message, OutputSchema
from utinix.cortex.telemetry import PulseObserver
from utinix.pulse import PulseSettings, configure, flush, span

QUESTION = "What is the penalty for meter tampering for a domestic consumer?"
PASSAGES = [
    "Section 4.2: Tampering with a domestic meter attracts a penalty of twice the assessed loss.",
    "The canteen opens at 8 am on working days.",
    "Section 4.3: Repeat tampering within a year leads to disconnection after notice.",
    "Annual leave requests go to the reporting officer at least a week in advance.",
] * 5  # 20 candidates, the P0 rerank depth

# The fixed document shape the model writes; code renders it to docx/pdf/xlsx/csv/pptx/md.
FILE_SCHEMA = OutputSchema(
    "file_document",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["format", "title", "blocks"],
        "properties": {
            "format": {"enum": ["docx", "pdf", "xlsx", "csv", "pptx", "md"]},
            "title": {"type": "string", "maxLength": 200},
            "blocks": {
                "type": "array",
                "maxItems": 40,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["kind"],
                    "properties": {
                        "kind": {"enum": ["heading", "paragraph", "bullets", "table"]},
                        "text": {"type": "string"},
                        "items": {"type": "array", "items": {"type": "string"}},
                        "header": {"type": "array", "items": {"type": "string"}},
                        "rows": {
                            "type": "array",
                            "items": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
            },
        },
    },
)


class _Calls:
    """Keeps records for the report and forwards them to Pulse like production does."""

    def __init__(self) -> None:
        self.records: list[CallRecord] = []
        self._pulse = PulseObserver()

    def record(self, call: CallRecord) -> None:
        self.records.append(call)
        self._pulse.record(call)


def _pct(values: list[float], q: float) -> float:
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1]


async def _timed(
    label: str, runs: int, fn: Callable[[], Awaitable[Any]], out: list[str]
) -> list[float]:
    await fn()  # warm: first call compiles graphs and fills the prefix cache
    times: list[float] = []
    for _ in range(runs):
        t = time.perf_counter()
        with span("bench.request"):  # stands in for the HTTP request span a real call sits in
            await fn()
        times.append((time.perf_counter() - t) * 1000)
    out.append(f"{label:<34} p50 {_pct(times, 50):8.1f} ms   p95 {_pct(times, 95):8.1f} ms")
    return times


async def run(catalogue_path: str, runs: int = 10) -> int:
    calls = _Calls()
    cortex = VLLMCortex(load_catalogue(catalogue_path), observer=calls)
    out: list[str] = []
    try:
        ready = await cortex.ready()
        out.append("ready: " + ", ".join(f"{k}={'yes' if v else 'NO'}" for k, v in ready.items()))
        if not all(ready.values()):
            sys.stdout.write("\n".join(out) + "\n")
            return 1

        vec = (await cortex.embed([QUESTION], kind="query"))[0]
        out.append(f"embed dim {len(vec)}")
        await _timed("embed 1 query", runs, lambda: cortex.embed([QUESTION], kind="query"), out)
        await _timed(
            "embed 32 passages", runs, lambda: cortex.embed(PASSAGES[:32], kind="document"), out
        )

        hits = await cortex.rerank(QUESTION, PASSAGES, top_n=3)
        top = PASSAGES[hits[0].index]
        out.append(f"rerank top hit: {top[:60]!r} score {hits[0].score:.3f}")
        if "Tampering" not in top and "tampering" not in top:
            out.append("FAIL rerank did not put a tampering passage first")
            return 1
        await _timed("rerank 20 passages", runs, lambda: cortex.rerank(QUESTION, PASSAGES), out)

        swift = [Message("user", f"Classify as policy, hr or other. One word only: {QUESTION}")]
        await _timed("swift classify", runs, lambda: cortex.complete(ChatAlias.SWIFT, swift), out)

        grounded = [
            Message("system", "Answer only from the passages. Cite the section. Be brief."),
            Message("user", "Passages:\n" + "\n".join(PASSAGES[:4]) + f"\n\nQuestion: {QUESTION}"),
        ]
        await _timed(
            "reason answer (full)", runs, lambda: cortex.complete(ChatAlias.REASON, grounded), out
        )
        answers = [c for c in calls.records if c.alias == "reason" and c.outcome == "ok"]
        ftt = [c.first_token_ms for c in answers if c.first_token_ms is not None]
        tps = [
            c.completion_tokens / ((c.latency_ms - (c.first_token_ms or 0)) / 1000)
            for c in answers
            if c.completion_tokens > 1 and c.latency_ms > (c.first_token_ms or 0)
        ]
        out.append(
            f"{'reason first token':<34} p50 {_pct(ftt, 50):8.1f} ms   p95 {_pct(ftt, 95):8.1f} ms"
        )
        if tps:
            out.append(f"{'reason decode, one user':<34} {statistics.median(tps):8.1f} tok/s")

        draft = [
            Message(
                "user",
                "Write a one-page circular to staff about meter tampering penalties, with a "
                "short table of offence and penalty. Format: docx.",
            )
        ]
        t = time.perf_counter()
        doc = await cortex.complete(ChatAlias.DRAFT, draft, output=FILE_SCHEMA)
        parsed = json.loads(doc.text)
        out.append(
            f"draft file: format={parsed['format']} blocks={len(parsed['blocks'])} "
            f"tokens={doc.usage.completion_tokens} in {(time.perf_counter() - t):.1f} s"
        )

        burst = 32
        t = time.perf_counter()
        results = await asyncio.gather(
            *(cortex.complete(ChatAlias.REASON, grounded) for _ in range(burst)),
            return_exceptions=True,
        )
        ok = [r for r in results if not isinstance(r, BaseException)]
        tokens = sum(r.usage.completion_tokens for r in ok)
        wall = time.perf_counter() - t
        out.append(
            f"burst {burst} answers: {len(ok)}/{burst} ok in {wall:.1f} s, "
            f"{tokens / wall:.0f} tok/s total"
        )
        return 0 if len(ok) == burst else 1
    except CortexError as exc:
        out.append(f"FAIL {type(exc).__name__}: {exc}")
        return 1
    finally:
        await cortex.aclose()
        sys.stdout.write("\n".join(out) + "\n")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.stderr.write("usage: python -m utinix.cortex.bench <catalogue.yaml>\n")
        return 2
    settings = PulseSettings.from_env("utinix-bench", __version__)
    configure(settings)
    code = asyncio.run(run(args[0]))
    flush()
    if settings.metrics_port:
        time.sleep(20)  # let Prometheus scrape the final values of this short-lived process
    return code


if __name__ == "__main__":
    raise SystemExit(main())
