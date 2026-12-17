"""Runs the rails of one stage and turns their findings into a verdict and decision records.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from utinix.shield.ports import (
    CheckContext,
    Clock,
    DecisionRecord,
    DecisionSink,
    Outcome,
    RailMode,
    RailResult,
    RailUnavailable,
    Stage,
    Verdict,
)


class Rail[RequestT](Protocol):
    """One narrow check. ``default_mode`` applies until policy sets another."""

    @property
    def name(self) -> str: ...

    @property
    def version(self) -> str: ...

    @property
    def default_mode(self) -> RailMode: ...

    @property
    def fail_closed(self) -> bool: ...

    async def check(self, request: RequestT) -> RailResult: ...


@dataclass(frozen=True, slots=True)
class StageRun:
    """Runs rails concurrently; shadow rails are recorded but never change the outcome."""

    stage: Stage
    sink: DecisionSink
    clock: Clock
    modes: Mapping[str, RailMode]

    async def run[RequestT](
        self, context: CheckContext, rails: Sequence[Rail[RequestT]], request: RequestT
    ) -> Verdict:
        active = [(rail, self.modes.get(rail.name, rail.default_mode)) for rail in rails]
        results = await asyncio.gather(
            *(_timed(rail, mode, request) for rail, mode in active if mode is not RailMode.OFF)
        )
        enforced = [r for r in results if r.mode is RailMode.ENFORCE]
        outcome = max((r.outcome for r in enforced), key=lambda o: o.rank, default=Outcome.PASS)
        texts = [r.text for r in enforced if r.text is not None]
        refusals = [r.refusal for r in enforced if r.outcome is outcome and r.refusal]
        await self.sink.record([self._record(context, r) for r in results])
        return Verdict(
            stage=self.stage,
            outcome=outcome,
            results=tuple(results),
            text=texts[-1] if texts else None,
            refusal=refusals[0] if refusals else None,
        )

    def _record(self, context: CheckContext, result: RailResult) -> DecisionRecord:
        return DecisionRecord(
            at=self.clock.now(),
            request_id=context.request_id,
            assistant_id=context.assistant_id,
            stage=self.stage,
            rail=result.rail,
            rule_version=result.rule_version,
            mode=result.mode,
            outcome=result.outcome,
            reason=result.reason,
            score=result.score,
            latency_ms=result.latency_ms,
        )


async def _timed[RequestT](rail: Rail[RequestT], mode: RailMode, request: RequestT) -> RailResult:
    start = time.perf_counter()
    try:
        result = await rail.check(request)
    except RailUnavailable:
        outcome = Outcome.BLOCK if rail.fail_closed else Outcome.PASS
        result = RailResult(rail.name, rail.version, outcome, "rail_unavailable")
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    return replace(result, mode=mode, latency_ms=elapsed_ms)
