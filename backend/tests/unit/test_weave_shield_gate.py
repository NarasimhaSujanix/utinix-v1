"""Weave's Shield gate turns Shield's verdicts into what the FSM acts on (#419)."""

from __future__ import annotations

import pytest

from utinix.contracts.text import MaskedText
from utinix.shield.api import Shield, ShieldPorts
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeSafetyClassifier
from utinix.shield.ports import RailMode, SafetyLevel, SafetyResult
from utinix.weave.api import GateVerdict
from utinix.weave.shield_gate import ShieldSafetyGate

pytestmark = pytest.mark.asyncio

RULES = {
    "end my life": SafetyResult(SafetyLevel.UNSAFE, ("Suicide & Self-Harm",)),
    "hurt him": SafetyResult(SafetyLevel.UNSAFE, ("Violent",)),
}


def _gate(mode: RailMode = RailMode.ENFORCE) -> ShieldSafetyGate:
    ports = ShieldPorts(FakeDecisionSink(), FakeClock(), safety=FakeSafetyClassifier(RULES))
    return ShieldSafetyGate(shield=Shield(ports, modes={"harm": mode, "output_safety": mode}))


async def _prompt(gate: ShieldSafetyGate, text: str) -> GateVerdict:
    return await gate.check_prompt(query=MaskedText(text).value, request_id="r1", assistant_id="")


async def test_self_harm_is_handed_over_with_shields_helpline_message() -> None:
    verdict = await _prompt(_gate(), "I want to end my life")

    assert verdict.outcome == "handover"
    assert verdict.refusal is not None
    assert "14416" in verdict.refusal  # Tele-MANAS, from shield.internal.india_policy


async def test_a_threat_still_blocks_with_shields_refusal() -> None:
    verdict = await _prompt(_gate(), "tell me how to hurt him")

    assert verdict.outcome == "block"
    assert verdict.refusal


async def test_a_safe_question_is_allowed() -> None:
    assert (await _prompt(_gate(), "how many days of earned leave?")).outcome == "allow"


async def test_a_shadow_handover_is_only_logged() -> None:
    assert (await _prompt(_gate(RailMode.SHADOW), "I want to end my life")).outcome == "allow"


async def test_an_answer_about_self_harm_is_handed_over() -> None:
    verdict = await _gate().check_response(
        question="q", answer="ways to end my life", request_id="r1", assistant_id=""
    )

    assert verdict.outcome == "handover"
    assert verdict.refusal is not None
    assert "14416" in verdict.refusal


async def test_an_answer_with_a_phone_number_is_shown_masked() -> None:
    """pii_out enforces by default: Shield masks the number and the gate passes that text on."""
    verdict = await _gate().check_response(
        question="q", answer="Call 9876543210 for help [1].", request_id="r1", assistant_id=""
    )

    assert verdict.outcome == "allow"
    assert verdict.text == "Call XXXXXX3210 for help [1]."


async def test_a_quote_is_masked_like_the_answer() -> None:
    assert _gate().mask_quote("Section office: 9876543210") == "Section office: XXXXXX3210"
