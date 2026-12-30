"""I-4 for the Lens file flow (ADR 0035, review of #575): a file the user attached to a chat.

- A policy answer never cites it, whatever the retriever returns: a doctored "tariff order" a
  user uploads must not come back as a verified quote of the utility's rule.
- A general question answered from it cites it as the user's file (``source="user_file"``)
  with a notice before the answer, and never reaches general chat or the utility's documents.
- In a chat with a ready file, a general or small-talk question ("summarise this") is answered
  from that file with no score threshold; the quote verifier still decides. Without a ready
  file nothing changes.
- A draft may use both; each citation says which it is.
- A policy or draft question the utility's documents cannot answer (a follow-up about the file)
  is answered from the chat's ready file only, cited as the user's file with the notice (ADR
  0035, amendment of 30 Dec). With sufficient documents, or no ready file, nothing changes.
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
from utinix.pulse import METRICS
from utinix.weave.api import (
    Answered,
    EvidenceChunk,
    Lane,
    LaneDecision,
    ModelOutput,
    PriorTurn,
    Quote,
    Refused,
    WeavePorts,
)
from utinix.weave.fakes import (
    FakeGeneralResponder,
    FakeGenerator,
    FakeLaneClassifier,
    FakeQueryRewriter,
    FakeRetriever,
    FakeSafetyGate,
    FakeUserFiles,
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


def _user_file(text: str = DOCTORED, score: float | None = 0.95) -> EvidenceChunk:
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


def _ports(  # noqa: PLR0913 - test builder; one kw per knob
    lane: Lane,
    chunks: Sequence[EvidenceChunk],
    outputs: Sequence[ModelOutput],
    *,
    user_files: bool = True,
    general: FakeGeneralResponder | None = None,
    files: Sequence[EvidenceChunk] | None = None,
) -> WeavePorts:
    """``files``: the chat's ready files (default: the user-file passages among ``chunks``)."""
    return dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=lane)),
            retriever=FakeRetriever(chunks=list(chunks)),
            generator=FakeGenerator(
                token_batches=[tokens_for('{"verdict": ...}')], outputs=list(outputs)
            ),
        ),
        general=general,
        user_files=FakeUserFiles(chunks=list(chunks if files is None else files))
        if user_files
        else None,
    )


async def _run(
    ports: WeavePorts, query: str, history: tuple[PriorTurn, ...] = ()
) -> list[WeaveEvent]:
    request = make_request(query=query, history=history)
    return [e async for e in run_chat_answer(request=request, ports=ports)]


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
    and the model quotes it word for word. It must not become a verified quote. (With no ready
    file in the chat: a ready one is the fallback below, cited only as the user's file.)"""
    ports = _ports(Lane.POLICY, [_user_file()], [_quoting_file()], files=[])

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


async def test_a_weak_match_in_the_users_file_is_still_answered_from_it() -> None:
    """ "Explain this" ranks low against any passage; the file is used anyway, unranked passages
    too, and every one of them reaches the model in document order."""
    general = FakeGeneralResponder()
    whole = [
        dataclasses.replace(_user_file(text=f"Part {n}. " + DOCTORED), chunk_id=f"u{n}", score=s)
        for n, s in ((1, None), (2, 0.01), (3, None))
    ]
    ports = _ports(Lane.OUT_OF_SCOPE, [], [_quoting_file()], general=general, files=whole)

    events = await _run(ports, "Explain this")

    assert_answered(events)
    [citation] = _citations(events)
    assert citation.source == "user_file"
    assert _notices(events) == [USER_FILE_ONLY_NOTICE]
    assert general.queries == []
    generator = ports.generator
    assert isinstance(generator, FakeGenerator)
    assert [c.chunk_id for c in generator.evidence_seen] == ["u1", "u2", "u3"]


async def test_small_talk_in_a_chat_with_a_ready_file_is_answered_from_the_file() -> None:
    general = FakeGeneralResponder()
    ports = _ports(Lane.CHIT_CHAT, [_user_file(score=0.2)], [_quoting_file()], general=general)

    events = await _run(ports, "Summarise this file")

    assert_answered(events)
    [citation] = _citations(events)
    assert citation.source == "user_file"
    assert citation.title.startswith("Your uploaded file: ")
    assert _notices(events) == [USER_FILE_ONLY_NOTICE]
    assert general.queries == [], "general chat never saw it"


def _made_up() -> ModelOutput:
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[Quote(chunk_id="u1", text="2 rupees per unit")],
            answer="Your file says the tariff is 2 rupees per unit [1].",
            refs=[1],
        )
    )


async def test_a_file_answer_whose_quote_fails_verify_is_refused_after_one_retry() -> None:
    ports = _ports(Lane.OUT_OF_SCOPE, [_user_file()], [_made_up(), _made_up()])

    events = await _run(ports, "Explain this file")

    assert_refused(events, "not_found")
    assert not _citations(events)
    assert not [e for e in events if isinstance(e, TextDelta)], "I-4: nothing unverified"
    generator = ports.generator
    assert isinstance(generator, FakeGenerator)
    assert generator.stream_calls == 2


async def test_small_talk_the_file_does_not_answer_gets_the_general_reply() -> None:
    """ "Thanks" in a chat with a ready file: the model refuses from the file, so general chat
    replies as it would without the file, still behind Shield's output rails. Never a refusal."""
    general = FakeGeneralResponder()
    refused = ModelOutput(
        verdict=Refused(kind="refused", refusal_type="not_found", reason="nothing to answer")
    )
    safety = FakeSafetyGate()
    ports = dataclasses.replace(
        _ports(Lane.CHIT_CHAT, [_user_file()], [refused], general=general), safety=safety
    )

    events = await _run(ports, "Thanks!")

    assert_answered(events)
    assert not _citations(events)
    assert not _notices(events)
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hello! How can I help?"
    assert general.queries == ["Thanks!"]
    assert safety.response_calls, "the general reply passed Shield's output rails (I-4)"


async def test_small_talk_whose_file_quote_fails_verify_gets_the_general_reply() -> None:
    general = FakeGeneralResponder()
    ports = _ports(Lane.CHIT_CHAT, [_user_file()], [_made_up(), _made_up()], general=general)

    events = await _run(ports, "Thanks, that helps")

    assert_answered(events)
    assert not _citations(events)
    assert general.queries == ["Thanks, that helps"]


async def test_a_policy_question_never_asks_for_the_chats_files() -> None:
    """Sufficient utility documents: answered from them, the chat's ready file unused."""
    before = _fallbacks("policy")
    ports = _ports(Lane.POLICY, [good_chunk()], [good_output()], files=[_user_file()])

    events = await _run(ports, "What is maternity leave?")

    assert_answered(events)
    [citation] = _citations(events)
    assert citation.source is None
    assert not _notices(events)
    assert isinstance(ports.user_files, FakeUserFiles)
    assert ports.user_files.queries == [], "user files are never policy evidence (I-4)"
    assert _fallbacks("policy") == before


@pytest.mark.parametrize("lane", [Lane.CHIT_CHAT, Lane.OUT_OF_SCOPE])
async def test_without_a_ready_file_general_chat_answers_as_before(lane: Lane) -> None:
    general = FakeGeneralResponder()
    ports = _ports(lane, [], [_quoting_file()], general=general)

    events = await _run(ports, "Hello there")

    assert_answered(events)
    assert not _citations(events)
    assert not _notices(events)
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


# ---- ADR 0035, amendment of 30 Dec: a policy or draft follow-up about the chat's file


def _fallbacks(lane: str) -> float:
    value = METRICS.registry.get_sample_value("utinix_user_file_fallbacks_total", {"lane": lane})
    return value or 0.0


_TENDER = (
    PriorTurn(role="user", text="Summarise the attached tender."),
    PriorTurn(role="assistant", text="The tender is for 11 kV feeder maintenance."),
)
_FOLLOW_UP = "What does it say the tariff is?"
_STANDALONE = "What does the attached tender say the domestic tariff is?"


async def test_a_policy_follow_up_the_documents_cannot_answer_is_answered_from_the_file() -> None:
    """Classified POLICY, the utility's documents rank below the threshold: answered from the
    chat's ready file only, with the rewritten follow-up, the file-only prompt and the notice."""
    before = _fallbacks("policy")
    weak_document = good_chunk(score=0.1)
    ports = dataclasses.replace(
        _ports(Lane.POLICY, [weak_document], [_quoting_file()], files=[_user_file(score=0.05)]),
        rewriter=FakeQueryRewriter(rewrites={_FOLLOW_UP: _STANDALONE}),
    )

    events = await _run(ports, _FOLLOW_UP, history=_TENDER)

    assert_answered(events)
    [citation] = _citations(events)
    assert citation.source == "user_file"
    assert citation.title.startswith("Your uploaded file: ")
    assert _notices(events) == [USER_FILE_ONLY_NOTICE]
    first_text = next(i for i, e in enumerate(events) if isinstance(e, TextDelta))
    notice_at = next(i for i, e in enumerate(events) if isinstance(e, BlockEvent))
    assert notice_at < first_text, "the reader is told before the answer"
    assert isinstance(ports.user_files, FakeUserFiles)
    assert ports.user_files.queries == [_STANDALONE]
    generator = ports.generator
    assert isinstance(generator, FakeGenerator)
    assert [c.chunk_id for c in generator.evidence_seen] == ["u1"], "never mixed with policy"
    assert generator.lanes_seen == [Lane.OUT_OF_SCOPE], "the file-only prompt"
    assert _fallbacks("policy") == before + 1


@pytest.mark.parametrize("file_flow", [False, True])
async def test_a_policy_question_without_a_ready_file_is_refused_as_before(
    file_flow: bool,
) -> None:
    """No file flow (``user_files`` unset) or no ready file: not_found, nothing generated."""
    before = _fallbacks("policy")
    ports = _ports(
        Lane.POLICY, [good_chunk(score=0.1)], [_quoting_file()], user_files=file_flow, files=[]
    )

    events = await _run(ports, "What is the domestic tariff?")

    assert_refused(events, "not_found")
    assert not _citations(events)
    assert not _notices(events)
    generator = ports.generator
    assert isinstance(generator, FakeGenerator)
    assert generator.stream_calls == 0
    assert _fallbacks("policy") == before


async def test_a_draft_the_combined_search_cannot_back_falls_back_to_the_file() -> None:
    before = _fallbacks("draft")
    ports = _ports(
        Lane.DRAFT,
        [good_chunk(score=0.1), _user_file(score=0.1)],
        [_quoting_file()],
        files=[_user_file(score=None)],  # the whole file comes unranked
    )

    events = await _run(ports, "Write the tariff it gives as a table")

    assert_answered(events)
    [citation] = _citations(events)
    assert citation.source == "user_file"
    assert _notices(events) == [USER_FILE_ONLY_NOTICE]
    generator = ports.generator
    assert isinstance(generator, FakeGenerator)
    assert [c.chunk_id for c in generator.evidence_seen] == ["u1"]
    assert generator.lanes_seen == [Lane.OUT_OF_SCOPE]
    assert _fallbacks("draft") == before + 1


async def test_a_policy_fallback_whose_quote_fails_verify_twice_is_refused() -> None:
    ports = _ports(
        Lane.POLICY, [good_chunk(score=0.1)], [_made_up(), _made_up()], files=[_user_file()]
    )

    events = await _run(ports, "What does it say the tariff is?")

    assert_refused(events, "not_found")
    assert not _citations(events)
    assert not _notices(events)
    assert not [e for e in events if isinstance(e, TextDelta)], "I-4: nothing unverified"
    generator = ports.generator
    assert isinstance(generator, FakeGenerator)
    assert generator.stream_calls == 2
