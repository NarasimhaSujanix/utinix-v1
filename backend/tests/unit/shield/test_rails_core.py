"""Rails core: shadow never decides, the strongest enforced outcome wins, and the decision log
gets ids and codes only (AD-SF-11, I-1)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from utinix.contracts.text import MaskedText
from utinix.shield.api import Shield, ShieldPorts
from utinix.shield.fakes import FakeClock, FakeDecisionSink
from utinix.shield.internal.engine import Rail, StageRun
from utinix.shield.ports import (
    CheckContext,
    InputRequest,
    Outcome,
    RailMode,
    RailResult,
    RailUnavailable,
    Stage,
    Verdict,
)

CTX = CheckContext("req-1", "hr_policy", "en")
REQUEST = InputRequest(CTX, MaskedText("secret leave question"))


@dataclass
class StubRail:
    name: str
    outcome: Outcome
    default_mode: RailMode = RailMode.ENFORCE
    fail_closed: bool = False
    unavailable: bool = False
    version: str = "v1"

    async def check(self, request: InputRequest) -> RailResult:
        if self.unavailable:
            raise RailUnavailable(self.name)
        text = "rewritten" if self.outcome is Outcome.REDACT else None
        refusal = "Sorry" if self.outcome is Outcome.BLOCK else None
        return RailResult(self.name, "v1", self.outcome, "code", 0.9, text=text, refusal=refusal)


async def run(
    *rails: StubRail, modes: dict[str, RailMode] | None = None
) -> tuple[Verdict, FakeDecisionSink]:
    sink = FakeDecisionSink()
    typed: list[Rail[InputRequest]] = list(rails)
    verdict = await StageRun(Stage.INPUT, sink, FakeClock(), modes or {}).run(CTX, typed, REQUEST)
    return verdict, sink


async def test_strongest_enforced_outcome_wins_and_repr_hides_text() -> None:
    verdict, _ = await run(
        StubRail("a", Outcome.FLAG), StubRail("b", Outcome.BLOCK), StubRail("c", Outcome.REDACT)
    )
    assert (verdict.outcome, verdict.refusal, verdict.text) == (Outcome.BLOCK, "Sorry", "rewritten")
    assert verdict.blocked
    assert "Sorry" not in repr(verdict)
    assert "rewritten" not in repr(verdict)


async def test_shadow_rails_are_recorded_but_never_decide() -> None:
    verdict, sink = await run(StubRail("a", Outcome.BLOCK, default_mode=RailMode.SHADOW))
    assert (verdict.outcome, verdict.refusal) == (Outcome.PASS, None)
    assert [(r.rail, r.mode, r.outcome) for r in sink.records] == [
        ("a", RailMode.SHADOW, Outcome.BLOCK)
    ]


async def test_policy_modes_override_defaults_and_off_skips() -> None:
    modes = {"a": RailMode.OFF, "b": RailMode.SHADOW}
    verdict, sink = await run(
        StubRail("a", Outcome.BLOCK), StubRail("b", Outcome.BLOCK), modes=modes
    )
    assert verdict.outcome is Outcome.PASS
    assert [r.rail for r in sink.records] == ["b"]


@pytest.mark.parametrize(
    ("fail_closed", "expected"), [(True, Outcome.BLOCK), (False, Outcome.PASS)]
)
async def test_unavailable_model_follows_the_rail_fail_mode(
    fail_closed: bool, expected: Outcome
) -> None:
    verdict, sink = await run(
        StubRail("a", Outcome.PASS, fail_closed=fail_closed, unavailable=True)
    )
    assert verdict.outcome is expected
    assert sink.records[0].reason == "rail_unavailable"


async def test_decision_records_carry_ids_and_codes_not_text() -> None:
    _, sink = await run(StubRail("a", Outcome.REDACT))
    record = sink.records[0]
    assert (record.request_id, record.assistant_id, record.stage) == (
        "req-1",
        "hr_policy",
        Stage.INPUT,
    )
    assert (record.at, record.score) == (FakeClock().at, 0.9)
    assert "secret" not in repr(sink.records)
    assert "rewritten" not in repr(sink.records)


async def test_shield_records_one_row_per_input_rail() -> None:
    sink = FakeDecisionSink()
    shield = Shield(ShieldPorts(sink, FakeClock()))
    verdict = await shield.check_input(REQUEST)
    assert verdict.outcome is Outcome.PASS
    assert [r.rail for r in sink.records] == [r.name for r in shield.input_rails()]
