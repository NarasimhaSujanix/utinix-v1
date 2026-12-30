"""Patterns an admin adds on the Personal data page act on live text; removed ones stop (AD-SF-06).

Each pattern says what happens in prompts, answers and logs, as the built-in identifiers do.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest

from utinix.shield import api
from utinix.shield.api import (
    ApprovedPatternChange,
    CustomPattern,
    CustomPatternRegistry,
    CustomPatternSet,
    Shield,
    ShieldPorts,
    apply_pattern_change,
    live_patterns,
    mask,
    mask_for_logs,
)
from utinix.shield.fakes import FakeClock, FakeDecisionSink
from utinix.shield.internal.custom_patterns import validate
from utinix.shield.internal.pii_policy import PiiAction
from utinix.shield.ports import CheckContext, OutputRequest

EMP = CustomPattern("emp", "EMP_NO", r"\bEMP[0-9]{6}\b", should_match=("EMP123456",))
QUESTION = "my staff number is EMP123456, why is my bill high?"


@pytest.fixture(autouse=True)
def _no_live_patterns() -> Iterator[None]:
    """The process-wide list starts and ends empty, so no test leaks a pattern into another."""
    api._LIVE_PATTERNS.live = None  # pyright: ignore[reportPrivateUsage]  # reset between tests
    yield
    api._LIVE_PATTERNS.live = None  # pyright: ignore[reportPrivateUsage]  # reset between tests


def _approved(after: CustomPatternSet, approver: str = "hmac-b") -> ApprovedPatternChange:
    return ApprovedPatternChange("cr-1", "hmac-a", approver, after)


def _answer(text: str) -> OutputRequest:
    return OutputRequest(CheckContext("r", "billing"), mask("whom to contact?"), text)


def test_an_added_pattern_masks_the_question_and_a_removed_one_stops() -> None:
    assert mask(QUESTION).value == QUESTION  # not in the list: left as typed
    assert apply_pattern_change(_approved(CustomPatternSet(1, (EMP,)))) == []
    assert mask(QUESTION).value == "my staff number is [EMP_NO], why is my bill high?"
    assert mask_for_logs(QUESTION).value.startswith("my staff number is [EMP_NO]")
    assert live_patterns() == CustomPatternSet(1, (EMP,))
    assert apply_pattern_change(_approved(CustomPatternSet(2))) == []  # removed: a set without it
    assert mask(QUESTION).value == QUESTION


@pytest.mark.parametrize(
    ("requester", "approver"), [("hmac-a", "hmac-a"), ("hmac-a", ""), ("", "x")]
)
def test_the_live_list_changes_only_with_two_different_people(
    requester: str, approver: str
) -> None:
    """I-9: the requester can't approve their own pattern, and nothing changes when refused."""
    change = ApprovedPatternChange("cr-1", requester, approver, CustomPatternSet(1, (EMP,)))
    assert apply_pattern_change(change) == ["change:not_four_eyes"]
    assert live_patterns() is None
    assert mask(QUESTION).value == QUESTION


def test_the_live_list_is_not_exported() -> None:
    """No writable registry is public: only ``apply_pattern_change`` changes the live list."""
    assert "CUSTOM_PATTERNS" not in api.__all__
    assert not any(isinstance(getattr(api, n), CustomPatternRegistry) for n in api.__all__)
    assert not hasattr(Shield(ShieldPorts(FakeDecisionSink(), FakeClock())), "custom_patterns")


@pytest.mark.parametrize("bad_id", ["9876543210", "Ravi", "emp no", "e", "x" * 41])
def test_a_pattern_id_is_a_slug_and_a_bad_one_is_never_echoed(bad_id: str) -> None:
    """I-1: ids reach rail reasons and the decision log, so a bad id is named by position."""
    errors = validate(CustomPatternSet(1, (EMP, replace(EMP, id=bad_id))))
    assert errors == ["#2:bad_id"]
    assert all(bad_id not in e for e in errors)


@pytest.mark.parametrize("answer_action", [PiiAction.MASK, PiiAction.BLOCK, PiiAction.ALLOW])
async def test_the_answer_follows_the_pattern_action(answer_action: PiiAction) -> None:
    registry = CustomPatternRegistry()
    shield = Shield(ShieldPorts(FakeDecisionSink(), FakeClock()), patterns=registry)
    answer = "Your staff number EMP123456 is on the bill."
    pattern = replace(EMP, answer=answer_action)
    assert registry.publish(CustomPatternSet(1, (pattern,))) == []
    verdict = await shield.check_output(_answer(answer))
    if answer_action is PiiAction.BLOCK:
        assert verdict.blocked
        assert verdict.text is None
        assert verdict.refusal == "I can't share those details in an answer."  # not "bank account"
        assert shield.mask_answer(answer).value == "Your staff number [EMP_NO] is on the bill."
    elif answer_action is PiiAction.MASK:
        assert verdict.text == "Your staff number [EMP_NO] is on the bill."
    else:
        assert verdict.text == answer
    assert registry.remove("emp") == []  # removed: the same answer goes out unchanged
    verdict = await shield.check_output(_answer(answer))
    assert not verdict.blocked
    assert verdict.text == answer


async def test_allowed_in_answers_still_masked_for_the_model() -> None:
    registry = CustomPatternRegistry()
    shield = Shield(ShieldPorts(FakeDecisionSink(), FakeClock()), patterns=registry)
    assert registry.publish(CustomPatternSet(1, (replace(EMP, answer=PiiAction.ALLOW),))) == []
    report = await shield.mask_message(QUESTION)
    assert report.text.value == "my staff number is [EMP_NO], why is my bill high?"
    assert shield.mask_answer(QUESTION).value == QUESTION


@pytest.mark.parametrize(
    ("pattern", "error"),
    [
        (replace(EMP, prompt=PiiAction.BLOCK), "emp:prompt_action_not_allowed"),
        (replace(EMP, prompt=PiiAction.SHOW_TO_PERMITTED), "emp:prompt_action_not_allowed"),
        (replace(EMP, log=PiiAction.ALLOW), "emp:log_action_not_allowed"),
        (replace(EMP, answer=PiiAction.ALLOW_INTERNAL), "emp:answer_action_not_allowed"),
    ],
)
def test_actions_the_built_in_policy_forbids_are_refused(
    pattern: CustomPattern, error: str
) -> None:
    patterns = CustomPatternSet(1, (pattern,))
    assert validate(patterns) == [error]
    assert CustomPatternRegistry().publish(patterns) == [error]
