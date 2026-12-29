"""The grounded answer step counts one question per request, regenerations included (POL-GW-01)."""

from __future__ import annotations

from utinix.api.wiring import GatewayGenerator
from utinix.conduit.fakes import FakeCaller, FakeGateway
from utinix.weave import Lane


async def test_a_regenerated_answer_is_sent_as_the_same_question() -> None:
    gateway = FakeGateway()
    generator = GatewayGenerator(gateway, FakeCaller("u-1"))

    for hint in (None, "The last answer failed its checks."):
        stream = generator.stream(query="q", evidence=[], lane=Lane.POLICY, regenerate_hint=hint)
        _ = [token async for token in stream]

    assert gateway.questions == [True, False]
