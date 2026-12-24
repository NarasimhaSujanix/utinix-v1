"""One more search in the documents' words when the first finds nothing relevant (Spark A,
24 Dec): "What documents are needed for a new domestic connection?" scored 0.16 against the
clause "A complete application has: proof of ownership...", so it was refused unread."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

import pytest

from tests.unit._asserts import (
    assert_answered,
    assert_refused,
    good_chunk,
    good_output,
    make_ports,
    make_request,
)
from utinix.weave.api import EvidenceChunk, Lane, PriorTurn
from utinix.weave.fakes import FakeGenerator, FakeQueryRewriter, FakeRetriever
from utinix.weave.internal.events import WeaveEvent
from utinix.weave.internal.fsm import run_chat_answer

ASKED = "What documents are needed for a new domestic connection?"
REWORDED = "What must a complete application for a new LT connection include?"


@dataclasses.dataclass(slots=True)
class _ByQuery(FakeRetriever):
    """Weak evidence for the question as typed, strong for the documents' wording."""

    strong_for: str = REWORDED

    async def retrieve(  # noqa: PLR0913 - the Retriever port's signature
        self,
        *,
        query: str,
        lane: Lane,
        user_hash: bytes,
        groups: frozenset[str],
        collections: frozenset[str],
        as_of: str | None = None,
        limit: int = 20,
    ) -> Sequence[EvidenceChunk]:
        del lane, user_hash, groups, collections, as_of, limit
        self.queries.append(query)
        return [good_chunk(score=0.97 if query == self.strong_for else 0.16)]


async def _run(rewriter: FakeQueryRewriter | None, retriever: _ByQuery) -> list[WeaveEvent]:
    base = make_ports(retriever=retriever, generator=FakeGenerator(outputs=[good_output()]))
    ports = dataclasses.replace(base, rewriter=rewriter)
    return [e async for e in run_chat_answer(request=make_request(query=ASKED), ports=ports)]


@pytest.mark.asyncio
async def test_a_weak_first_search_is_tried_again_in_the_documents_words() -> None:
    rewriter = FakeQueryRewriter(rewordings={ASKED: REWORDED})
    retriever = _ByQuery()

    events = await _run(rewriter, retriever)

    assert_answered(events)
    assert retriever.queries == [ASKED, REWORDED]
    assert rewriter.reworded == [ASKED]


@pytest.mark.asyncio
async def test_a_rewording_that_finds_nothing_better_still_refuses() -> None:
    rewriter = FakeQueryRewriter(rewordings={ASKED: "Something else entirely?"})

    events = await _run(rewriter, _ByQuery())

    assert_refused(events, "not_found")


@pytest.mark.asyncio
async def test_without_a_rewriter_the_gate_refuses_as_before() -> None:
    retriever = _ByQuery()

    events = await _run(None, retriever)

    assert_refused(events, "not_found")
    assert retriever.queries == [ASKED]


@pytest.mark.asyncio
async def test_a_weak_follow_up_searches_with_the_previous_question_and_answer() -> None:
    """Spark A, 24 Dec (H21): "Make that a table." searched as typed found nothing; the
    previous answer holds the facts, so searching with it finds the clauses it cited."""
    history = (
        PriorTurn(role="user", text="How many days of earned leave do contract staff get?"),
        PriorTurn(role="assistant", text="Earned leave is not admissible to contract staff [1]."),
    )
    exchange = (
        "How many days of earned leave do contract staff get? "
        "Earned leave is not admissible to contract staff [1]."
    )
    retriever = _ByQuery(strong_for=exchange)
    base = make_ports(retriever=retriever, generator=FakeGenerator(outputs=[good_output()]))
    ports = dataclasses.replace(base, rewriter=FakeQueryRewriter())
    request = make_request(query="Make that a table.", history=history)

    events = [e async for e in run_chat_answer(request=request, ports=ports)]

    assert_answered(events)
    assert retriever.queries[-1] == exchange
