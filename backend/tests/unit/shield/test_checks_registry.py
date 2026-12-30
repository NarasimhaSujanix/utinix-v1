"""The console's eleven checks: wording, rail mapping, current modes, decision labels,
plain-English reasons, overview counts and maturity level."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from utinix.shield.api import (
    CHECKS,
    CheckId,
    Shield,
    ShieldPorts,
    check_of,
    explain,
    maturity_level,
    summarise,
)
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeTextScorer
from utinix.shield.ports import DecisionRecord, Outcome, RailMode, Stage

RECORD = DecisionRecord(
    datetime(2026, 1, 1, tzinfo=UTC), "r", "a", Stage.INPUT, "injection", "v1.0",
    RailMode.ENFORCE, Outcome.BLOCK, "injection_score", 0.9, 1.0,
)  # fmt: skip


def test_the_eleven_console_checks_in_order() -> None:
    assert [c.label for c in CHECKS] == [
        "Injection and jailbreak",
        "Topic and policy",
        "Personal data (in)",
        "Abuse and toxicity",
        "Passage scan",
        "Tool permission and approval",
        "Grounded in sources",
        "Personal data (out)",
        "Safe language",
        "Conversation flow",
        "Format and schema",
    ]
    rails = [r for c in CHECKS for r in c.rails]
    assert len(rails) == len(set(rails)), "a rail belongs to one check"
    assert check_of("tier0.phone") is CheckId.PERSONAL_DATA_IN
    assert check_of("indirect_injection") is CheckId.PASSAGE_SCAN
    assert check_of("unknown") is None


def test_current_modes_follow_ports_and_policy() -> None:
    ports = ShieldPorts(FakeDecisionSink(), FakeClock(), injection=FakeTextScorer())
    modes = {c.id: m for c, m in Shield(ports, {"injection": RailMode.ENFORCE}).checks()}
    assert modes[CheckId.INJECTION] is RailMode.ENFORCE
    assert modes[CheckId.PERSONAL_DATA_IN] is RailMode.ENFORCE
    assert modes[CheckId.PERSONAL_DATA_OUT] is RailMode.ENFORCE
    assert modes[CheckId.GROUNDED] is RailMode.SHADOW
    assert modes[CheckId.ABUSE] is RailMode.SHADOW  # no model, but the word list runs (#534)
    assert modes[CheckId.TOPIC] is RailMode.OFF


@pytest.mark.parametrize(
    ("reason", "text"),
    [
        ("masked:consumer_number,phone", "Consumer number, phone masked"),
        ("unsupported:1/2", "1 of 2 sentences not supported, regenerated"),
        ("removed_unsupported:1/3", "1 of 3 sentences not supported, removed"),
        ("blocked:named_records", "Topic blocked (named records)"),
        ("injection_pattern", 'Known injection pattern, e.g. "ignore previous rules"'),
        ("removed:1,invisible:0", "Removed: 1,invisible: 0"),
    ],
)
def test_reasons_read_like_the_console(reason: str, text: str) -> None:
    assert explain(replace(RECORD, reason=reason)) == text


def test_summary_counts_enforced_decisions_and_shadow_hits() -> None:
    records = [
        RECORD,
        replace(RECORD, rail="tier0.phone", outcome=Outcome.REDACT, reason="masked:phone"),
        replace(RECORD, rail="grounding", outcome=Outcome.RETRY, reason="unsupported:1/2"),
        replace(RECORD, rail="abuse", outcome=Outcome.PASS, reason="clean"),
        replace(RECORD, rail="output_safety", mode=RailMode.SHADOW, reason="output_safety_score"),
    ]
    summary = summarise(records)
    assert dict(summary.decisions) == {"Block": 1, "Redact": 1, "Retry": 1, "Pass": 1}
    assert dict(summary.hits) == {
        CheckId.INJECTION: 1,
        CheckId.PERSONAL_DATA_IN: 1,
        CheckId.GROUNDED: 1,
    }
    assert dict(summary.shadow_hits) == {CheckId.SAFE_LANGUAGE: 1}


@pytest.mark.parametrize(
    ("ticks", "level"),
    [
        ([True] * 6, 4),
        ([True] * 4 + [False] * 2, 3),
        ([True, True, False, False, False, False], 2),
        ([False] * 5 + [True], 1),
        ([False] * 6, 0),
    ],
)
def test_maturity_level(ticks: list[bool], level: int) -> None:
    assert maturity_level(ticks) == level
