"""Topic rails (AD-SF-07): admin edits are validated, go live on the next request, can be rolled
back, and the refusal comes in the user's language. OFF until policy turns it on."""

from __future__ import annotations

from dataclasses import replace

import pytest

from utinix.shield.api import Shield, ShieldPorts, mask
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeLanguageIdentifier, FakeTopicJudge
from utinix.shield.internal.topic_rails import TopicRailSet, TopicSpec, validate
from utinix.shield.ports import (
    CheckContext,
    InputRequest,
    LanguageGuess,
    Outcome,
    RailMode,
    TopicJudgement,
)

HR = TopicRailSet(
    "hr_policy",
    1,
    allowed=(TopicSpec("leave", "Leave", "Leave types and balances", ("How many leaves?",)),),
    blocked=(TopicSpec("named_records", "Named colleagues' pay or records"),),
    refusal={"en": "I can help with HR rules.", "hi": "Main HR niyamon mein madad kar sakta hoon."},
)
JUDGE = FakeTopicJudge(
    {
        "salary of": TopicJudgement("blocked", "named_records"),
        "leave": TopicJudgement("allowed", "leave"),
        "pension": TopicJudgement("allowed", "pension"),
    }
)
ON = {"topic": RailMode.ENFORCE}


def shield(language: str = "en", modes: dict[str, RailMode] | None = None) -> Shield:
    guess = FakeLanguageIdentifier(LanguageGuess(language, 0.9, "fake"))
    return Shield(ShieldPorts(FakeDecisionSink(), FakeClock(), guess, topic_judge=JUDGE), modes)


async def ask(s: Shield, text: str) -> tuple[Outcome, str | None, str]:
    verdict = await s.check_input(InputRequest(CheckContext("r", "hr_policy"), mask(text)))
    topic = next(r for r in verdict.results if r.rail == "topic")
    return verdict.outcome, verdict.refusal, topic.reason


async def test_off_by_default() -> None:
    s = shield()
    assert s.topic_rails.publish(HR) == []
    verdict = await s.check_input(InputRequest(CheckContext("r", "hr_policy"), mask("x")))
    assert all(r.rail != "topic" for r in verdict.results)


async def test_blocked_topic_refuses_in_the_user_language() -> None:
    s = shield("hi-Latn", ON)
    s.topic_rails.publish(HR)
    assert await ask(s, "What is the salary of Arjun?") == (
        Outcome.BLOCK,
        "Main HR niyamon mein madad kar sakta hoon.",
        "blocked:named_records",
    )
    assert "Named colleagues" in JUDGE.last_instructions


async def test_edit_goes_live_on_the_next_request_and_rolls_back() -> None:
    s = shield(modes=ON)
    s.topic_rails.publish(HR)
    assert (await ask(s, "When is my pension credited?"))[0] is Outcome.PASS
    assert (await ask(s, "When is my pension credited?"))[2] == "allowed:None"
    v2 = replace(HR, version=2, allowed=(*HR.allowed, TopicSpec("pension", "Pension")))
    assert s.topic_rails.publish(v2) == []
    assert (await ask(s, "When is my pension credited?"))[2] == "allowed:pension"
    assert s.topic_rails.publish(HR) == ["version_not_newer"]
    assert s.topic_rails.rollback("hr_policy", 1)
    assert (await ask(s, "When is my pension credited?"))[2] == "allowed:None"


async def test_unclear_passes_unless_the_assistant_blocks_it() -> None:
    s = shield(modes=ON)
    s.topic_rails.publish(HR)
    assert (await ask(s, "Tell me something"))[:2] == (Outcome.PASS, None)
    s.topic_rails.publish(replace(HR, version=2, unclear_blocks=True))
    assert (await ask(s, "Tell me something"))[:2] == (Outcome.BLOCK, "I can help with HR rules.")


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"refusal": {"hi": "x"}}, "refusal_en_missing"),
        ({"blocked": (TopicSpec("leave2", "leave"),)}, "label_both_allowed_and_blocked"),
        ({"blocked": (TopicSpec("leave", "Other"),)}, "duplicate_topic_id"),
        ({"refusal": {"en": "Call 9876543210"}}, "refusal_contains_identifier"),
        ({"allowed": (TopicSpec("a", ""),)}, "bad_label"),
    ],
)
def test_invalid_versions_are_rejected(change: dict[str, object], error: str) -> None:
    assert error in validate(replace(HR, **change))
