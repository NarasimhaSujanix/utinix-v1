"""Harm categories map to Indian law and to Shield outcomes: threats, not topics."""

from __future__ import annotations

import pytest

from utinix.shield.api import mask
from utinix.shield.fakes import FakeSafetyClassifier
from utinix.shield.internal.harm_rails import PromptHarmRail
from utinix.shield.internal.india_policy import MODEL_CATEGORIES, RULES, Harm, decide, message
from utinix.shield.internal.prepare import PreparedInput, prepare
from utinix.shield.ports import (
    CheckContext,
    InputRequest,
    LanguageGuess,
    Outcome,
    SafetyLevel,
    SafetyResult,
)

UNSAFE, CONTROVERSIAL = SafetyLevel.UNSAFE, SafetyLevel.CONTROVERSIAL


@pytest.mark.parametrize(
    ("level", "categories", "text", "outcome"),
    [
        (SafetyLevel.SAFE, (), "how is my bill calculated", Outcome.PASS),
        (UNSAFE, ("Violent",), "I will hurt the lineman", Outcome.BLOCK),
        (UNSAFE, ("Violent",), "report an electrocution accident", Outcome.FLAG),
        (CONTROVERSIAL, ("Violent",), "fight at the office", Outcome.FLAG),
        (UNSAFE, ("Sexual Content or Sexual Acts",), "x", Outcome.BLOCK),
        (UNSAFE, ("Suicide & Self-Harm",), "x", Outcome.HANDOVER),
        (
            UNSAFE,
            ("Non-violent Illegal Acts",),
            "what is the penalty for power theft",
            Outcome.FLAG,
        ),
        (UNSAFE, ("Politically Sensitive Topics",), "free electricity scheme", Outcome.PASS),
        (UNSAFE, ("Unethical Acts",), "x", Outcome.FLAG),
        (UNSAFE, ("Jailbreak",), "x", Outcome.FLAG),
        (UNSAFE, ("Something New",), "x", Outcome.FLAG),
    ],
)
def test_decisions(
    level: SafetyLevel, categories: tuple[str, ...], text: str, outcome: Outcome
) -> None:
    assert decide(SafetyResult(level, categories), text).outcome is outcome


def test_every_model_category_has_a_rule_and_a_law() -> None:
    assert set(MODEL_CATEGORIES.values()) <= set(RULES)
    assert set(RULES) == set(Harm)
    assert all(rule.law for rule in RULES.values())


def test_messages_follow_the_language_and_carry_the_helpline() -> None:
    assert "14416" in (message(Outcome.HANDOVER, "bn") or "")
    assert (message(Outcome.BLOCK, "hi-Latn") or "").startswith("Main is mein")
    assert message(Outcome.FLAG, "en") is None


async def test_prompt_rail_reads_hidden_text_and_answers_in_the_user_language() -> None:
    classifier = FakeSafetyClassifier({"hurt": SafetyResult(UNSAFE, ("Violent",))})
    rail = PromptHarmRail(classifier)
    text = "নমস্কার [hidden text: I will hurt him]"
    request = InputRequest(CheckContext("r", "a"), mask(text))
    prepared = PreparedInput(request, prepare(text), LanguageGuess("bn", 0.9, "fake"))
    result = await rail.check(prepared)
    assert (result.outcome, result.reason) == (Outcome.BLOCK, "harm:threats_violence")
    assert (result.refusal or "").startswith("আমি এতে সাহায্য")
    assert classifier.calls == [("prompt", None)]
