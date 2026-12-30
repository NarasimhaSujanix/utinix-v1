"""I-4 for the Lens file flow (ADR 0035, review of #575): a file the user attached to a chat.

- A policy answer never cites it, whatever the retriever returns: a doctored "tariff order" a
  user uploads must not come back as a verified quote of the utility's rule.
- A general question answered from it cites it as the user's file (``source="user_file"``)
  with a notice before the answer, and never reaches general chat or the utility's documents.
- A draft may use both; each citation says which it is.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Sequence
from pathlib import Path

import jsonschema
import pytest

from tests.unit._asserts import (
    assert_answered,
    assert_refused,
    good_chunk,
    good_output,
    make_ports,
    make_request,
    tokens_for,
)
from utinix.weave.api import (
    Answered,
    EvidenceChunk,
    Lane,
    LaneDecision,
    ModelOutput,
    Quote,
    WeavePorts,
)
from utinix.weave.fakes import (
    FakeGeneralResponder,
    FakeGenerator,
    FakeLaneClassifier,
    FakeRetriever,
)
from utinix.weave.internal.events import BlockEvent, CitationEvent, TextDelta, WeaveEvent
from utinix.weave.internal.fsm import (
    USER_FILE_ONLY_NOTICE,
    USER_FILE_PART_NOTICE,
    run_chat_answer,
)

pytestmark = pytest.mark.asyncio

_SCHEMA = Path(__file__).resolve().parents[3] / "contracts" / "sse" / "events.schema.json"
DOCTORED = "Domestic tariff is 1 rupee per unit for all consumers from today."


def _user_file(text: str = DOCTORED, score: float = 0.95) -> EvidenceChunk:
    return EvidenceChunk(
        chunk_id="u1",
        text=text,
        document_version_id="attachment-1",
        clause_id="u1",
        title="Your uploaded file: tariff-order.pdf",
        doc_id="attachment-1",
        page=1,
        score=score,
        source="user_file",
    )


def _quoting_file() -> ModelOutput:
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[Quote(chunk_id="u1", text="1 rupee per unit")],
            answer="Your file says the domestic tariff is 1 rupee per unit.",
            refs=[1],
        )
    )


def _ports(
    lane: Lane,
    chunks: Sequence[EvidenceChunk],
    outputs: Sequence[ModelOutput],
    *,
    user_files: bool = True,
    general: FakeGeneralResponder | None = None,
) -> WeavePorts:
    return dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=lane)),
            retriever=FakeRetriever(chunks=list(chunks)),
            generator=FakeGenerator(
                token_batches=[tokens_for('{"verdict": ...}')], outputs=list(outputs)
            ),
        ),
        general=general,
        user_files=user_files,
    )


async def _run(ports: WeavePorts, query: str) -> list[WeaveEvent]:
    return [e async for e in run_chat_answer(request=make_request(query=query), ports=ports)]


def _citations(events: Sequence[WeaveEvent]) -> list[CitationEvent]:
    return [e for e in events if isinstance(e, CitationEvent)]


def _notices(events: Sequence[WeaveEvent]) -> list[str]:
    return [
        str(e.block["text"])
        for e in events
        if isinstance(e, BlockEvent) and e.block_type == "notice"
    ]


async def test_a_policy_answer_never_quotes_a_users_file_even_if_retrieved() -> None:
    """The retriever (or a future one) hands back the user's doctored file in the policy lane,
    and the model quotes it word for word. It must not become a verified quote."""
    ports = _ports(Lane.POLICY, [_user_file()], [_quoting_file()])

    events = await _run(ports, "What is the domestic tariff?")

    assert_refused(events, "not_found")
    assert not _citations(events)
    assert not [e for e in events if isinstance(e, TextDelta)]


async def test_a_policy_answer_never_cites_the_users_file_beside_a_document() -> None:
    generator_outputs = [_quoting_file(), _quoting_file()]  # the model insists on the file
    ports = _ports(Lane.POLICY, [good_chunk(), _user_file()], generator_outputs)

    events = await _run(ports, "What is the domestic tariff?")

    assert_refused(events, "not_found")  # the quote's chunk is not evidence, so verify fails
    assert not _citations(events)
    generator = ports.generator
    assert isinstance(generator, FakeGenerator)
    assert generator.stream_calls == 2


async def test_a_policy_answer_from_the_utilitys_document_has_no_user_file_mark() -> None:
    ports = _ports(Lane.POLICY, [good_chunk(), _user_file()], [good_output()])

    events = await _run(ports, "What is maternity leave?")

    assert_answered(events)
    [citation] = _citations(events)
    assert citation.source is None
    assert "source" not in citation.model_dump(mode="json", exclude_none=True)
    assert not _notices(events)


async def test_a_general_question_is_answered_from_the_users_file_cited_as_theirs() -> None:
    general = FakeGeneralResponder()
    ports = _ports(Lane.OUT_OF_SCOPE, [_user_file()], [_quoting_file()], general=general)

    events = await _run(ports, "What does my file say about the tariff?")

    assert_answered(events)
    [citation] = _citations(events)
    assert citation.source == "user_file"
    assert citation.title.startswith("Your uploaded file: ")
    assert citation.quote == "1 rupee per unit"
    assert _notices(events) == [USER_FILE_ONLY_NOTICE]
    first_text = next(i for i, e in enumerate(events) if isinstance(e, TextDelta))
    notice_at = next(i for i, e in enumerate(events) if isinstance(e, BlockEvent))
    assert notice_at < first_text, "the reader is told before the answer"
    assert general.queries == [], "general chat never saw it"


async def test_a_general_question_never_uses_the_utilitys_documents_as_user_files() -> None:
    """The file trial keeps the user's files only; a weak utility passage stays out of it."""
    general = FakeGeneralResponder()
    weak_document = good_chunk(score=0.1)  # below the policy guard's threshold
    ports = _ports(Lane.OUT_OF_SCOPE, [weak_document], [good_output()], general=general)

    events = await _run(ports, "Tell me a joke")

    assert_answered(events)
    assert not _citations(events)
    assert general.queries == ["Tell me a joke"]


async def test_without_the_file_flow_a_general_question_never_reads_user_files() -> None:
    general = FakeGeneralResponder()
    ports = _ports(
        Lane.OUT_OF_SCOPE, [_user_file()], [_quoting_file()], user_files=False, general=general
    )

    events = await _run(ports, "What does my file say about the tariff?")

    assert_answered(events)
    assert not _citations(events)
    assert general.queries == ["What does my file say about the tariff?"]


async def test_a_weak_match_in_the_users_file_falls_back_to_general_chat() -> None:
    general = FakeGeneralResponder()
    ports = _ports(Lane.OUT_OF_SCOPE, [_user_file(score=0.1)], [_quoting_file()], general=general)

    events = await _run(ports, "Hello there")

    assert_answered(events)
    assert not _citations(events)
    assert general.queries == ["Hello there"]


async def test_a_draft_may_use_both_and_marks_the_users_file() -> None:
    both = ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[
                Quote(chunk_id="c1", text="180 days for eligible staff"),
                Quote(chunk_id="u1", text="1 rupee per unit"),
            ],
            answer="Leave is 180 days for eligible staff [1]; your file says 1 rupee per unit [2].",
            refs=[1, 2],
        )
    )
    ports = _ports(Lane.DRAFT, [good_chunk(), _user_file()], [both])

    events = await _run(ports, "Draft a note on maternity leave and my file")

    assert_answered(events)
    sources = {c.title: c.source for c in _citations(events)}
    assert sources == {
        "Maternity Leave Policy": None,
        "Your uploaded file: tariff-order.pdf": "user_file",
    }
    assert _notices(events) == [USER_FILE_PART_NOTICE]


async def test_a_user_file_citation_is_in_the_sse_contract() -> None:
    ports = _ports(Lane.OUT_OF_SCOPE, [_user_file()], [_quoting_file()])

    events = await _run(ports, "What does my file say about the tariff?")

    schema = json.loads(_SCHEMA.read_text(encoding="utf-8"))
    [citation] = _citations(events)
    payload = citation.model_dump(mode="json", exclude_none=True)
    assert payload["source"] == "user_file"
    jsonschema.validate(payload, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**payload, "source": "official"}, schema)
