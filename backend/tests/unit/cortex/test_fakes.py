"""Fakes honour the ports, so code tested against them works against the real client."""

from __future__ import annotations

import math

from utinix.cortex.fakes import FakeChatModel, FakeEmbedder, FakeReranker
from utinix.cortex.ports import (
    ChatAlias,
    ChatModelPort,
    EmbedderPort,
    Finished,
    Message,
    RerankerPort,
    TextDelta,
)


def test_fakes_satisfy_ports() -> None:
    assert isinstance(FakeChatModel(), ChatModelPort)
    assert isinstance(FakeEmbedder(), EmbedderPort)
    assert isinstance(FakeReranker(), RerankerPort)


async def test_fake_chat_streams_then_finishes_once() -> None:
    fake = FakeChatModel(script=["hello there world"])
    events = [e async for e in fake.stream(ChatAlias.REASON, [Message("user", "hi")])]
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "hello there world"
    assert [type(e) for e in events].count(Finished) == 1
    assert isinstance(events[-1], Finished)
    assert fake.calls[0][0] is ChatAlias.REASON


async def test_fake_embedder_is_deterministic_and_unit_length() -> None:
    a, b, c = await FakeEmbedder(dim=8).embed(["x", "x", "y"], kind="document")
    assert a == b != c
    assert math.isclose(sum(v * v for v in a), 1.0)


async def test_fake_reranker_orders_by_overlap() -> None:
    hits = await FakeReranker().rerank(
        "meter tamper penalty", ["holiday list", "tamper penalty rules", "meter"], top_n=2
    )
    assert [h.index for h in hits] == [1, 2]
