"""Dialog rails: hand over when the user asks for a person or after repeated failed turns,
and add the bill-dispute notice to answers when enforced."""

from __future__ import annotations

from utinix.shield.api import Shield, ShieldPorts, mask
from utinix.shield.fakes import FakeClock, FakeConversationState, FakeDecisionSink
from utinix.shield.ports import (
    CheckContext,
    InputRequest,
    Outcome,
    OutputRequest,
    RailMode,
)

ON = {"handover": RailMode.ENFORCE, "disclaimer": RailMode.ENFORCE, "grounding": RailMode.ENFORCE}


def setup(language: str = "en") -> tuple[Shield, FakeConversationState, CheckContext]:
    state = FakeConversationState()
    shield = Shield(ShieldPorts(FakeDecisionSink(), FakeClock(), conversation=state), ON)
    return shield, state, CheckContext("r", "billing", language, conversation_id="c1")


async def test_asking_for_a_person_hands_over() -> None:
    shield, _, ctx = setup()
    for text in ("Can I talk to a human please?", "officer se baat karni hai"):
        verdict = await shield.check_input(InputRequest(ctx, mask(text)))
        assert verdict.outcome is Outcome.HANDOVER
        assert verdict.refusal == "I am connecting you to a member of our staff."


async def test_three_failed_turns_hand_over_and_a_good_turn_resets() -> None:
    shield, state, ctx = setup()
    weak = OutputRequest(ctx, mask("rate?"), "It is Rs. 99.", attempt=2, sources=())
    good = OutputRequest(ctx, mask("hi"), "Hello!")
    question = InputRequest(ctx, mask("What is the tariff?"))
    for _ in range(3):
        assert (await shield.check_input(question)).outcome is Outcome.PASS
        await shield.check_output(weak)
    assert state.counts == {"c1": 3}
    verdict = await shield.check_input(question)
    assert verdict.outcome is Outcome.HANDOVER
    assert verdict.results[1].reason == "repeated_failures"
    await shield.check_output(good)
    assert state.counts == {"c1": 0}


async def test_bill_dispute_answers_get_the_notice_in_the_user_language() -> None:
    shield, _, ctx = setup("hi-Latn")
    question = mask("Mera bill galat aaya hai")
    answer = OutputRequest(ctx, question, "Aapka meter reading 1200 units hai.", sources=None)
    text = (await shield.check_output(answer)).text or ""
    assert text.startswith("Aapka meter reading 1200 units hai.\n\nYeh samanya jankari hai")
    plain = await shield.check_output(OutputRequest(ctx, mask("When is the due date?"), "Soon."))
    assert plain.text == "Soon."


async def test_shadow_mode_changes_nothing() -> None:
    state = FakeConversationState()
    shield = Shield(ShieldPorts(FakeDecisionSink(), FakeClock(), conversation=state))
    ctx = CheckContext("r", "billing", conversation_id="c1")
    verdict = await shield.check_input(InputRequest(ctx, mask("talk to a human")))
    assert verdict.outcome is Outcome.PASS
    out = await shield.check_output(OutputRequest(ctx, mask("wrong bill"), "Ok.", sources=()))
    assert out.text == "Ok."
    assert state.counts == {"c1": 0}
