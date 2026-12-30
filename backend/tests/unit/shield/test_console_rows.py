"""Rows for the console's Checks and Personal data tables, built from Shield's own rails, modes,
decision counts and masker, so the admin API cannot drift from what Shield does (AD-SF-02,
AD-SF-04)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from utinix.shield.api import (
    CHECKS,
    DEFAULT_POLICY,
    CheckId,
    Shield,
    ShieldPorts,
    pii_rows,
    summarise,
)
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeTextScorer, FakeTopicJudge
from utinix.shield.internal.console import check_rows
from utinix.shield.ports import DecisionRecord, IdentifierKind, Outcome, RailMode, Stage

K = IdentifierKind
RECORD = DecisionRecord(
    datetime(2026, 1, 1, tzinfo=UTC), "r1", "a", Stage.INPUT, "injection", "v1.0",
    RailMode.ENFORCE, Outcome.BLOCK, "injection_score", 0.9, 1.0,
)  # fmt: skip


def _shield(
    injection: FakeTextScorer | None = None, modes: dict[str, RailMode] | None = None
) -> Shield:
    return Shield(ShieldPorts(FakeDecisionSink(), FakeClock(), injection=injection), modes=modes)


def test_check_rows_keep_the_console_wording_and_order() -> None:
    rows = _shield().check_rows()
    assert [r.id for r in rows] == list(CheckId)
    injection = rows[0]
    assert (injection.check, injection.where, injection.on_failure) == (
        "Injection and jailbreak",
        "input",
        "Block",
    )
    assert injection.catches.startswith("Hidden instructions")


def test_check_rows_show_the_real_mode() -> None:
    """Enforce, Monitor (shadow) or Off: what Shield runs, not what the mockup shows."""
    shield = _shield(injection=FakeTextScorer())
    rows = {r.id: r for r in shield.check_rows()}
    assert rows[CheckId.INJECTION].mode == "Monitor"
    assert rows[CheckId.PERSONAL_DATA_IN].mode == "Enforce"
    assert rows[CheckId.ABUSE].mode == "Monitor"  # no model, but the word list runs (#534)
    assert rows[CheckId.TOPIC].mode == "Off"  # no topic judge wired
    on = _shield(FakeTextScorer(), {"injection": RailMode.ENFORCE})
    assert {r.id: r for r in on.check_rows()}[CheckId.INJECTION].mode == "Enforce"


def test_check_rows_carry_the_running_rails_version() -> None:
    rows = {r.id: r for r in _shield(injection=FakeTextScorer()).check_rows()}
    assert rows[CheckId.INJECTION].rule_version == "v1.1"
    assert rows[CheckId.PERSONAL_DATA_IN].rule_version == "v1.0"  # Tier-0, same format
    assert rows[CheckId.TOPIC].rule_version == ""  # nothing runs, so no version


def test_the_highest_version_is_compared_by_number_not_text() -> None:
    def version(*versions: str) -> str:
        return check_rows([(CHECKS[0], RailMode.ENFORCE, versions)])[0].rule_version

    assert version("v1.9", "v1.10") == "v1.10"
    assert version("v1.10", "v2", "v1.9") == "v2"
    assert version() == ""


def test_a_switched_off_rail_shows_off_and_no_version() -> None:
    """The topic rail is OFF by default (AD-SF-07): wired but not running, so no version."""
    judge = Shield(ShieldPorts(FakeDecisionSink(), FakeClock(), topic_judge=FakeTopicJudge()))
    topic = {r.id: r for r in judge.check_rows()}[CheckId.TOPIC]
    assert (topic.mode, topic.rule_version) == ("Off", "")
    ports = ShieldPorts(FakeDecisionSink(), FakeClock(), abuse=FakeTextScorer())
    on = {r.id: r for r in Shield(ports).check_rows()}[CheckId.ABUSE]
    assert (on.mode, on.rule_version) == ("Monitor", "v1.0")
    modes = {"abuse": RailMode.OFF, "abuse_words": RailMode.OFF}
    off = {r.id: r for r in Shield(ports, modes).check_rows()}[CheckId.ABUSE]
    assert (off.mode, off.rule_version) == ("Off", "")


def test_check_rows_and_checks_agree_on_every_mode() -> None:
    shield = _shield(FakeTextScorer(), {"pii_out": RailMode.SHADOW})
    assert [r.mode for r in shield.check_rows()] == [
        {"enforce": "Enforce", "shadow": "Monitor", "off": "Off"}[m] for _, m in shield.checks()
    ]


def test_check_rows_count_enforced_and_shadow_hits() -> None:
    records = [
        RECORD,
        replace(RECORD, request_id="r2"),
        replace(RECORD, rail="tier0.phone", outcome=Outcome.REDACT, reason="masked:phone"),
        replace(RECORD, rail="output_safety", mode=RailMode.SHADOW, reason="output_safety_score"),
        replace(RECORD, rail="abuse", outcome=Outcome.PASS, reason="clean"),
    ]
    rows = {r.id: r for r in _shield().check_rows(summarise(records))}
    assert rows[CheckId.INJECTION].hits == 2
    assert rows[CheckId.PERSONAL_DATA_IN].hits == 1
    assert rows[CheckId.SAFE_LANGUAGE].hits == 1
    assert rows[CheckId.ABUSE].hits == 0
    assert all(r.hits == 0 for r in _shield().check_rows())


def test_summary_counts_distinct_requests() -> None:
    records = [RECORD, replace(RECORD, rail="tier0.phone"), replace(RECORD, request_id="r2")]
    assert summarise(records).requests == 2


def test_pii_rows_follow_the_policy_and_mask_the_example_with_the_real_masker() -> None:
    rows = {r.kind: r for r in pii_rows()}
    assert list(rows) == list(K)  # every identifier, Name and Long number included
    aadhaar = rows[K.AADHAAR]
    assert (aadhaar.identifier, aadhaar.prompts, aadhaar.answers, aadhaar.logs) == (
        "Aadhaar number",
        "Mask",
        "Mask",
        "Mask",
    )
    assert aadhaar.example_after_masking == "XXXX XXXX 2346"
    assert rows[K.BANK_ACCOUNT].answers == "Block"
    assert rows[K.EMAIL].prompts == "Allow internal"
    assert rows[K.ADDRESS].answers == "Show to permitted"
    assert rows[K.IFSC].example_after_masking == "SBIN0XXXXXX"


def test_pii_rows_use_the_policy_given() -> None:
    rule = replace(DEFAULT_POLICY[K.CONSUMER_NUMBER], example="consumer no 987654321")
    policy = {**DEFAULT_POLICY, K.CONSUMER_NUMBER: rule}
    rows = {r.kind: r for r in pii_rows(policy)}
    assert rows[K.CONSUMER_NUMBER].example_after_masking == "consumer no XXXXX4321"


def test_pii_rows_never_show_a_reversible_or_long_mask() -> None:
    """I-6 / ADR 0007: consumer numbers are masked everywhere, never tokenised, and Aadhaar,
    phone, consumer and voter-id masks keep at most the last four characters."""
    rows = {r.kind: r for r in pii_rows()}
    consumer = rows[K.CONSUMER_NUMBER]
    assert (consumer.prompts, consumer.answers, consumer.logs) == ("Mask", "Mask", "Mask")
    assert consumer.example_after_masking == "XXXXX6789"
    assert rows[K.VOTER_ID].example_after_masking == "XXXXXX4567"
    assert rows[K.PHONE].example_after_masking == "XXXXXX0219"
