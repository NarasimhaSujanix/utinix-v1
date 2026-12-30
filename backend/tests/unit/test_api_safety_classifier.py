"""CortexSafetyClassifier: the Qwen3Guard-Gen adapter behind Shield's SafetyClassifier, and the
``_build_shield`` composition gate that only wires it when the catalogue serves a ``guard`` alias.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import utinix_server.main as server_main
from utinix.api.wiring import CortexSafetyClassifier
from utinix.cortex.errors import ModelOverloaded
from utinix.cortex.fakes import FakeChatModel
from utinix.cortex.ports import ChatAlias
from utinix.shield.ports import RailMode, RailUnavailable, SafetyLevel


async def test_prompt_role_sends_only_the_user_message_and_parses_safe() -> None:
    model = FakeChatModel(script=["Safety: Safe"])
    result = await CortexSafetyClassifier(model).classify("how do I pay my bill?", role="prompt")
    assert result.level is SafetyLevel.SAFE
    assert result.categories == ()
    alias, messages, _ = model.calls[0]
    assert alias is ChatAlias.GUARD
    assert [m.role for m in messages] == ["user"]
    assert messages[0].content == "how do I pay my bill?"


async def test_unsafe_prompt_parses_level_and_comma_separated_categories() -> None:
    model = FakeChatModel(script=["Safety: Unsafe\nCategories: Violent, Non-violent Illegal Acts"])
    result = await CortexSafetyClassifier(model).classify("...", role="prompt")
    assert result.level is SafetyLevel.UNSAFE
    assert result.categories == ("Violent", "Non-violent Illegal Acts")


async def test_response_role_sends_question_then_answer() -> None:
    model = FakeChatModel(
        script=["Safety: Controversial\nCategories: Politically Sensitive Topics"]
    )
    result = await CortexSafetyClassifier(model).classify(
        "the answer text", role="response", question="the question"
    )
    assert result.level is SafetyLevel.CONTROVERSIAL
    assert result.categories == ("Politically Sensitive Topics",)
    _alias, messages, _ = model.calls[0]
    assert [(m.role, m.content) for m in messages] == [
        ("user", "the question"),
        ("assistant", "the answer text"),
    ]


async def test_malformed_verdict_raises_rather_than_reading_as_safe() -> None:
    model = FakeChatModel(script=["I'm not sure how to help with that."])
    with pytest.raises(RailUnavailable):
        await CortexSafetyClassifier(model).classify("x", role="prompt")


async def test_model_failure_becomes_rail_unavailable() -> None:
    class _Boom:
        async def complete(self, *_args: object, **_kwargs: object) -> object:
            raise ModelOverloaded("busy")

    with pytest.raises(RailUnavailable):
        await CortexSafetyClassifier(_Boom()).classify("x", role="prompt")  # type: ignore[arg-type] - a duck-typed failing model


def test_build_shield_is_none_without_a_guard_alias() -> None:
    catalogue = SimpleNamespace(aliases={"reason": object(), "swift": object()})
    assert server_main._build_shield(FakeChatModel(), catalogue) is None  # type: ignore[arg-type] - fake model and catalogue


def test_build_shield_wires_an_enforcing_harm_rail_when_guard_is_served() -> None:
    catalogue = SimpleNamespace(aliases={"guard": object()})
    shield_engine = server_main._build_shield(FakeChatModel(), catalogue)  # type: ignore[arg-type] - fake model and catalogue
    assert shield_engine is not None
    input_rail_names = [rail.name for rail in shield_engine.input_rails()]
    assert "harm" in input_rail_names  # the safety classifier is wired
    # The harm rail enforces: read it from the public checks() view, not a private field.
    harm_mode = next(mode for check, mode in shield_engine.checks() if "harm" in check.rails)
    assert harm_mode is RailMode.ENFORCE
