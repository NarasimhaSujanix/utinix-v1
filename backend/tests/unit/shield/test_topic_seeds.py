"""The four assistants' starting topic rails match the console and pass validation."""

from __future__ import annotations

from utinix.shield.api import TOPIC_RAIL_SEEDS, Shield, ShieldPorts, mask, seed_topic_rails
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeLanguageIdentifier, FakeTopicJudge
from utinix.shield.internal.topic_rails import validate
from utinix.shield.ports import (
    CheckContext,
    InputRequest,
    LanguageGuess,
    Outcome,
    RailMode,
    TopicJudgement,
)


def test_seeds_are_valid_and_match_the_console() -> None:
    assert [s.assistant_id for s in TOPIC_RAIL_SEEDS] == [
        "hr_policy_assistant",
        "bill_explainer",
        "safety_and_sop_search",
        "code_assistant",
    ]
    assert all(validate(s) == [] for s in TOPIC_RAIL_SEEDS)
    bill = TOPIC_RAIL_SEEDS[1]
    assert [t.label for t in bill.blocked] == [
        "Waiving charges",
        "Promises about disconnection",
        "Other consumers' bills",
    ]
    assert bill.blocked[0].id == "waiving_charges"


async def test_seeded_rails_refuse_with_the_console_message() -> None:
    judge = FakeTopicJudge({"waive": TopicJudgement("blocked", "waiving_charges")})
    ports = ShieldPorts(
        FakeDecisionSink(),
        FakeClock(),
        FakeLanguageIdentifier(LanguageGuess("en", 0.9, "fake")),
        topic_judge=judge,
    )
    shield = Shield(ports, {"topic": RailMode.ENFORCE})
    assert seed_topic_rails(shield.topic_rails) == []
    request = InputRequest(CheckContext("r", "bill_explainer"), mask("Please waive my late fee"))
    verdict = await shield.check_input(request)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.refusal == (
        "I can explain this bill. Decisions on waivers are made by the section officer."
    )
