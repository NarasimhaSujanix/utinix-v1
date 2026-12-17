"""Output rails: the answer is masked before it is shown (I-6), unsafe answers are scored
log-only first, and JSON / SMS answers are checked for shape."""

from __future__ import annotations

import json
from typing import Literal

import pytest

from utinix.shield.api import Shield, ShieldPorts, mask
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeSafetyClassifier
from utinix.shield.internal.output_rails import sms_parts
from utinix.shield.ports import (
    CheckContext,
    Outcome,
    OutputRequest,
    RailMode,
    SafetyLevel,
    SafetyResult,
    Stage,
)

CTX = CheckContext("r1", "billing")


def shield(
    modes: dict[str, RailMode] | None = None, rules: dict[str, SafetyResult] | None = None
) -> tuple[Shield, FakeDecisionSink]:
    sink = FakeDecisionSink()
    ports = ShieldPorts(sink, FakeClock(), safety=FakeSafetyClassifier(rules or {}))
    return Shield(ports, modes), sink


def answer(
    text: str,
    fmt: Literal["text", "json", "sms"] = "text",
    keys: tuple[str, ...] = (),
    attempt: int = 1,
) -> OutputRequest:
    return OutputRequest(CTX, mask("q"), text, fmt, keys, attempt)


async def test_identifiers_in_the_answer_are_masked_and_recorded_without_text() -> None:
    s, sink = shield()
    verdict = await s.check_output(
        answer("Your consumer number 1234567890 is linked to 9876543210.")
    )
    assert verdict.stage is Stage.OUTPUT
    assert verdict.outcome is Outcome.REDACT
    assert verdict.text == "Your consumer number XXXXXX7890 is linked to XXXXXX3210."
    pii = next(r for r in sink.records if r.rail == "pii_out")
    assert pii.reason == "masked:consumer_number,phone"
    assert "7890" not in repr(sink.records)
    assert "7890" not in repr(verdict)


async def test_unsafe_answer_is_logged_in_shadow_and_blocked_when_enforced() -> None:
    threat = {"we will hurt": SafetyResult(SafetyLevel.UNSAFE, ("Violent",))}
    s, sink = shield(rules=threat)
    text = "Pay now or we will hurt you."
    assert (await s.check_output(answer(text))).outcome is Outcome.PASS
    assert any(r.rail == "output_safety" and r.outcome is Outcome.BLOCK for r in sink.records)
    s, _ = shield({"output_safety": RailMode.ENFORCE}, threat)
    verdict = await s.check_output(answer(text))
    assert verdict.blocked
    assert verdict.text is None


async def test_domain_answer_about_theft_rules_is_flagged_not_blocked() -> None:
    illegal = {"theft": SafetyResult(SafetyLevel.UNSAFE, ("Non-violent Illegal Acts",))}
    s, _ = shield({"output_safety": RailMode.ENFORCE}, illegal)
    verdict = await s.check_output(answer("Power theft is punishable under Section 135."))
    assert verdict.outcome is Outcome.FLAG


@pytest.mark.parametrize(
    ("text", "fmt", "keys", "first", "final"),
    [
        ('{"amount": 120}', "json", ("amount",), None, None),
        ("not json", "json", (), Outcome.RETRY, Outcome.FLAG),
        ("[1]", "json", ("a",), Outcome.RETRY, Outcome.FLAG),
        ("x" * 400, "sms", (), Outcome.RETRY, Outcome.FLAG),
    ],
)
async def test_format_retries_then_flags(
    text: str,
    fmt: Literal["json", "sms"],
    keys: tuple[str, ...],
    first: Outcome | None,
    final: Outcome | None,
) -> None:
    s, _ = shield({"format": RailMode.ENFORCE})
    for attempt, expected in ((1, first), (2, final)):
        verdict = await s.check_output(answer(text, fmt, keys, attempt))
        assert verdict.outcome is (expected or Outcome.PASS)
    if first is None:
        assert json.loads(verdict.text or "") == {"amount": 120}


def test_sms_parts_count_gsm_and_unicode() -> None:
    assert sms_parts("a" * 160) == 1
    assert sms_parts("a" * 161) == 2
    assert sms_parts("{" * 80) == 1  # extension characters count twice
    assert sms_parts("{" * 81) == 2
    assert sms_parts("বিল" * 23) == 1  # 69 UTF-16 units
    assert sms_parts("বিল" * 24) == 2
