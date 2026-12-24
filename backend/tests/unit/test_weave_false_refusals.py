"""False refusals found in the HR and commercial run on Spark A (23 Dec): a list or table the
model copied onto one line failed verify, and a refusal that quoted the answer stood."""

from __future__ import annotations

import dataclasses

import pytest

from tests.unit._asserts import (
    assert_answered,
    assert_refused,
    good_chunk,
    make_ports,
    make_request,
    policy_classifier,
    tokens_for,
)
from utinix.weave.api import Answered, Lane, ModelOutput, Quote, Refused
from utinix.weave.fakes import FakeGenerator, FakeRetriever
from utinix.weave.internal.events import WeaveEvent
from utinix.weave.internal.fsm import original_span, run_chat_answer
from utinix.weave.internal.verification import normalize_for_verify

_BILL = (
    "14.2 Energy charge:\n- First 50 units: 50 units x Rs 3.00 = Rs 150.00\n"
    "- 51 to 200 units: 150 units x Rs 4.90 = Rs 735.00"
)
_TABLE = (
    "| Leave type | Regular staff | Contract staff |\n|---|---|---|\n"
    "| Earned Leave (EL) | Yes | No |\n| Casual Leave (CL) | Yes | Yes |"
)


@pytest.mark.parametrize(
    ("chunk", "quote"),
    [
        (_BILL, "14.2 Energy charge: - First 50 units: 50 units x Rs 3.00 = Rs 150.00 - 51"),
        (_TABLE, "| Leave type | Regular staff | Contract staff |---|---|---|---| Earned Leave"),
    ],
)
def test_a_list_or_table_joined_onto_one_line_still_verifies(chunk: str, quote: str) -> None:
    assert normalize_for_verify(quote) in normalize_for_verify(chunk)
    # ...and the citation still shows the source's own text, line breaks and all.
    assert original_span(chunk, quote).startswith(quote[:12].lstrip("| "))
    assert "\n" in original_span(chunk, quote)


def test_a_changed_table_cell_still_fails() -> None:
    quote = "| Earned Leave (EL) | Yes | Yes |"
    assert normalize_for_verify(quote) not in normalize_for_verify(_TABLE)


def test_a_hyphenated_word_is_not_a_bullet() -> None:
    assert normalize_for_verify("a non-domestic supply") == "a non-domestic supply"
    assert normalize_for_verify("cost - 5 units") == "cost 5 units"


_PATERNITY = "10.2 Accumulation: not accumulated. Within 6 months of the birth."


def _refused(reason: str) -> ModelOutput:
    return ModelOutput(verdict=Refused(kind="refused", refusal_type="not_found", reason=reason))


def _answered() -> ModelOutput:
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[Quote(chunk_id="c1", text="Within 6 months of the birth")],
            answer="Paternity leave must be taken within 6 months of the birth [1].",
            refs=[1],
        )
    )


async def _run(
    outputs: list[ModelOutput], *, score: float = 0.6
) -> tuple[list[WeaveEvent], FakeGenerator]:
    generator = FakeGenerator(token_batches=[tokens_for("x")] * len(outputs), outputs=outputs)
    chunk = dataclasses.replace(good_chunk(chunk_id="c1", text=_PATERNITY), score=score)
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[chunk]),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)
    return [e async for e in run_chat_answer(request=req, ports=ports)], generator


@pytest.mark.asyncio
async def test_a_refusal_that_quotes_the_answer_gets_one_more_attempt() -> None:
    """HR-08: "They only state that it must be taken 'Within 6 months of the birth'"."""
    refused = _refused("Sources give no days; they only say 'Within 6 months of the birth'.")

    events, generator = await _run([refused, _answered()])

    assert_answered(events)
    assert generator.stream_calls == 2


@pytest.mark.asyncio
async def test_a_refusal_over_relevant_sources_gets_one_more_look_and_then_stands() -> None:
    """Past the sufficiency gate, a refusal quoting nothing still gets a second look; a
    second refusal stands (I-4)."""
    refused = _refused("No source mentions 'night-time EV tariffs'.")

    events, generator = await _run([refused, refused])

    assert_refused(events, "not_found")
    assert generator.stream_calls == 2


@pytest.mark.asyncio
async def test_a_refusal_that_flips_to_an_answer_on_the_second_look_is_answered() -> None:
    """Spark A, 24 Dec (e8): top rerank 0.57, the model refused about half the time; the
    second look answers from the same sources."""
    events, generator = await _run(
        [_refused("No data for this consumer."), _answered()], score=0.57
    )

    assert_answered(events)
    assert generator.stream_calls == 2


@pytest.mark.asyncio
async def test_the_second_look_is_told_the_sources_are_relevant() -> None:
    events, generator = await _run([_refused("Not covered."), _answered()], score=0.57)

    assert_answered(events)
    assert generator.regenerate_hints[-1] == "refused_relevant_sources"


@pytest.mark.asyncio
async def test_a_second_refusal_after_the_hint_stands() -> None:
    refused = _refused("They only say 'Within 6 months of the birth' and no days.")

    events, generator = await _run([refused, refused])

    assert_refused(events, "not_found")
    assert generator.stream_calls == 2


@pytest.mark.asyncio
async def test_a_flat_refusal_with_a_closely_matching_source_gets_one_more_attempt() -> None:
    """HR-02: "No source addresses whether contract staff can take earned leave", with the
    clause that says it is not admissible ranked first."""
    refused = _refused("No source addresses this.")

    events, generator = await _run([refused, _answered()], score=0.97)

    assert_answered(events)
    assert generator.stream_calls == 2
