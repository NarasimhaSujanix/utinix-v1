"""The chat endpoint end to end on fakes: Weave over the real adapters, every event on the wire
checked against contracts/sse/events.schema.json."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import jsonschema
import pytest
import yaml

from utinix.api.app import create_app
from utinix.api.chat import _frames  # pyright: ignore[reportPrivateUsage] - test the guard
from utinix.api.dev_identity import Principal, dev_principal_from_env
from utinix.api.wiring import (
    _GENERAL_PROMPT,  # pyright: ignore[reportPrivateUsage] - assert the general-lane intent
    _LANE_PROMPT,  # pyright: ignore[reportPrivateUsage] - assert the draft-lane scope
    IST,
    ChatServices,
    InvalidAsOf,
    ManifestSources,
    Source,
    UtcClock,
    _hint_message,  # pyright: ignore[reportPrivateUsage] - covered to pin the hint wording (#77)
    as_of_time,
)
from utinix.conduit.fakes import FakeGateway
from utinix.contracts.text import MaskedText
from utinix.cortex import ModelTimeout, ModelUnavailable, Vector
from utinix.cortex.fakes import FakeChatModel, FakeEmbedder, FakeReranker
from utinix.cortex.ports import (
    ChatAlias,
    ChatEvent,
    Finished,
    Message,
    OutputSchema,
    RerankHit,
    TextDelta,
    Usage,
)
from utinix.vault.fakes import FakeChunk, FakeConversations, FakeRetrieval
from utinix.vault.ports import NewCitation, Requester
from utinix.weave import WeaveEvent
from utinix.weave.internal.events import EventEmitter

REPO = Path(__file__).resolve().parents[3]
EVENTS = json.loads((REPO / "contracts/sse/events.schema.json").read_text(encoding="utf-8"))
ORG = uuid4()
VERSION = uuid4()
DOCUMENT = uuid4()
CHUNK = uuid4()
TEXT = (
    "Clause 4.2. The penalty for meter tampering is three times the assessed energy charge "
    "for the period of tampering."
)
QUESTION = "What is the penalty for meter tampering"
LANE = json.dumps({"lane": "policy", "as_of": None})


def answer(
    quote: str = "The penalty for meter tampering is three times the assessed energy charge",
    body: str = "Three times the assessed energy charge [1].",
    language: str = "en",
) -> str:
    return json.dumps(
        {
            "verdict": {
                "kind": "answered",
                "quotes": [{"chunk_id": "S1", "text": quote}],
                "answer": body,
                "refs": [1],
                "language": language,
            }
        }
    )


class Sources:
    def __init__(self, known: Mapping[UUID, Source]) -> None:
        self.known = known

    async def describe(self, version_ids: Collection[UUID]) -> Mapping[UUID, Source]:
        return {v: self.known[v] for v in version_ids if v in self.known}


async def services(
    *replies: str,
    groups: frozenset[str] = frozenset({"billing"}),
    principal: bool = True,
    known: bool = True,
    messages: FakeConversations | None = None,
) -> ChatServices:
    embedder = FakeEmbedder()
    [vector] = await embedder.embed([TEXT], kind="document")
    chunk = FakeChunk(
        chunk_id=CHUNK,
        org_id=ORG,
        document_version_id=VERSION,
        content=TEXT,
        embedding=vector,
        audience=frozenset({"billing"}),
        status="effective",
        valid_from=datetime.now(UTC) - timedelta(days=30),
    )
    return ChatServices(
        principal=Principal("user-1", ORG, groups) if principal else None,
        gateway=FakeGateway(model=FakeChatModel(script=list(replies))),
        retrieval=FakeRetrieval(chunks=[chunk]),
        embedder=embedder,
        reranker=FakeReranker(),
        sources=Sources({VERSION: Source(DOCUMENT, "Supply Code 2024")} if known else {}),
        hmac_key=b"k" * 32,
        chats=messages,  # one Vault store holds both, as in the server
        messages=messages,
    )


async def post(
    chat: ChatServices | None, body: object, chat_id: str | None = None
) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            f"/api/v1/chats/{chat_id or uuid4()}/messages",
            content=json.dumps(body),
            headers={"Content-Type": "application/json"},
        )


def events(response: httpx.Response) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for frame in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in frame.splitlines())
        event = cast("dict[str, Any]", json.loads(fields["data"]))
        assert fields["event"] == event["type"]
        assert fields["id"] == str(event["seq"])
        jsonschema.validate(event, EVENTS)
        out.append(event)
    return out


async def test_a_grounded_answer_streams_text_then_a_verified_citation() -> None:
    response = await post(await services(LANE, answer()), {"content": QUESTION})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    got = events(response)
    assert [e["type"] for e in got] == [
        "message.started",
        "text.delta",
        "citation",
        "message.completed",
    ]
    citation = got[2]
    assert citation["title"] == "Supply Code 2024"
    assert citation["document_version_id"] == str(VERSION)
    assert citation["quote"] in TEXT
    assert got[-1]["outcome"] == "answered"


async def test_the_question_is_masked_before_any_model_sees_it() -> None:
    chat = await services(LANE, answer())
    response = await post(chat, {"content": f"{QUESTION}? My mobile is +91 98765 43210"})

    assert response.status_code == 200
    model = cast("FakeChatModel", cast("FakeGateway", chat.gateway).model)
    prompts = " ".join(m.content for _, messages, _ in model.calls for m in messages)
    assert "XXXXXX3210" in prompts
    assert "98765" not in prompts


async def test_a_quote_not_in_the_source_is_refused_after_one_retry() -> None:
    made_up = answer("The penalty is a fine of ten thousand rupees")
    response = await post(await services(LANE, made_up, made_up), {"content": QUESTION})
    got = events(response)
    assert [e["type"] for e in got] == ["message.started", "message.completed"]
    assert got[-1]["outcome"] == "refused"
    assert got[-1]["refusal_type"] == "not_found"


async def test_a_caller_outside_the_audience_gets_no_evidence() -> None:
    chat = await services(LANE, answer(), groups=frozenset({"hr"}))
    got = events(await post(chat, {"content": QUESTION}))
    assert got[-1]["refusal_type"] == "not_found"
    assert all(e["type"] != "citation" for e in got)


async def test_a_chunk_without_provenance_never_reaches_the_model() -> None:
    chat = await services(LANE, answer(), known=False)
    got = events(await post(chat, {"content": QUESTION}))
    assert got[-1]["refusal_type"] == "not_found"
    gateway = cast("FakeGateway", chat.gateway)
    assert len(gateway.calls) == 1  # the lane call only; no generation


async def test_small_talk_gets_a_plain_reply_without_retrieval() -> None:
    """ADR 0021: general chat is answered by the model, with no sources and no citations."""
    lane = json.dumps({"lane": "chit_chat", "as_of": None})
    chat = await services(lane, "Hello! How can I help you today?")
    got = events(await post(chat, {"content": "hello"}))
    assert got[-1]["outcome"] == "answered"
    assert "refusal_type" not in got[-1]
    reply = "".join(e["text"] for e in got if e["type"] == "text.delta")
    assert reply == "Hello! How can I help you today?"  # streamed as it is written
    assert not [e for e in got if e["type"] == "citation"]
    gateway = cast("FakeGateway", chat.gateway)
    assert len(gateway.calls) == 2  # the lane call and the reply; nothing retrieved or verified


async def test_an_unreadable_lane_reply_falls_back_to_the_grounded_lane() -> None:
    got = events(await post(await services("not json", answer()), {"content": QUESTION}))
    assert got[-1]["outcome"] == "answered"


async def test_the_spa_body_streams_the_same_grounded_answer() -> None:
    """The chat SPA posts ``{text, modelId, ...}``; it must stream the same grounded answer,
    with the SPA's model and assistant recorded on ``message.started``."""
    response = await post(
        await services(LANE, answer()),
        {"text": QUESTION, "modelId": "reason", "assistantId": "a1", "showThinking": True},
    )
    assert response.status_code == 200
    got = events(response)
    assert [e["type"] for e in got] == [
        "message.started",
        "text.delta",
        "citation",
        "message.completed",
    ]
    assert got[0]["model_alias"] == "reason"
    assert got[0]["assistant_id"] == "a1"
    assert got[-1]["outcome"] == "answered"


async def test_text_alone_without_model_id_still_answers() -> None:
    got = events(await post(await services(LANE, answer()), {"text": QUESTION}))
    assert got[-1]["outcome"] == "answered"
    assert got[0]["model_alias"] == "reason"


@pytest.mark.parametrize(
    "body",
    [
        {},  # no question at all
        {"content": QUESTION, "text": "other"},  # ambiguous: both question fields
        {"content": None},  # explicit null
        {"text": ""},  # empty question
        {"text": QUESTION, "research": True},  # not served yet: fail closed, never ignore
        {"text": QUESTION, "files": []},  # not served yet
    ],
)
async def test_bodies_we_cannot_honour_are_rejected(body: dict[str, object]) -> None:
    response = await post(await services(LANE, answer()), body)
    assert response.status_code == 400
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_request"


def test_the_contract_takes_content_or_text() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    schema = spec["components"]["schemas"]["NewMessage"]
    jsonschema.validate({"content": "x"}, schema)
    jsonschema.validate({"text": "x", "modelId": "reason", "showThinking": True}, schema)
    for bad in (
        {},
        {"content": "x", "text": "y"},
        {"content": "x", "research": True},
        {"content": None, "text": "x"},
    ):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)


@pytest.mark.parametrize(
    ("chat", "body", "chat_id", "status", "code"),
    [
        ("none", {"content": "x"}, None, 503, "chat_unavailable"),
        ("anonymous", {"content": "x"}, None, 401, "unauthenticated"),
        ("ok", {"content": ""}, None, 400, "invalid_request"),
        ("ok", {"content": "x", "user_id": "someone"}, None, 400, "invalid_request"),
        ("ok", {"content": "x"}, "not-a-uuid", 400, "invalid_request"),
    ],
)
async def test_problems_are_problem_json(
    chat: str, body: object, chat_id: str | None, status: int, code: str
) -> None:
    built = None if chat == "none" else await services(principal=chat != "anonymous")
    response = await post(built, body, chat_id)
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == code


def test_the_endpoint_is_in_the_contract() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    operation = spec["paths"]["/api/v1/chats/{chat_id}/messages"]["post"]
    assert operation["operationId"] == "postChatMessage"
    assert set(operation["responses"]) == {"200", "400", "401", "404", "503"}


class _BrokenEmbedder:
    """Embedder whose ``embed`` raises a ``CortexError``.

    The real Cortex embedder lives behind ``httpx`` and may raise ``ModelUnavailable``
    or ``ModelTimeout`` mid-request. Nothing in Weave or the FSM today catches those,
    so without the fix they escape ``run_chat_answer`` after ``message.started`` has
    already been yielded. The test pins that the stream closes cleanly: one ``error``
    event followed by ``message.completed{refused}``.
    """

    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    async def embed(self, texts: Sequence[str], *, kind: str = "document") -> Sequence[Vector]:
        del texts, kind
        raise self._exc


class _BrokenReranker:
    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    async def rerank(
        self, query: str, passages: Sequence[str], *, top_n: int
    ) -> Sequence[RerankHit]:
        del query, passages, top_n
        raise self._exc


async def _services_with(
    *, embedder: Any | None = None, reranker: Any | None = None
) -> ChatServices:
    real_embedder = FakeEmbedder()
    [vector] = await real_embedder.embed([TEXT], kind="document")
    chunk = FakeChunk(
        chunk_id=CHUNK,
        org_id=ORG,
        document_version_id=VERSION,
        content=TEXT,
        embedding=vector,
        audience=frozenset({"billing"}),
        status="effective",
        valid_from=datetime.now(UTC) - timedelta(days=30),
    )
    return ChatServices(
        principal=Principal("user-1", ORG, frozenset({"billing"})),
        gateway=FakeGateway(model=FakeChatModel(script=[LANE])),
        retrieval=FakeRetrieval(chunks=[chunk]),
        embedder=embedder or real_embedder,
        reranker=reranker or FakeReranker(),
        sources=Sources({VERSION: Source(DOCUMENT, "Supply Code 2024")}),
        hmac_key=b"k" * 32,
    )


USER_ID = str(uuid4())


async def _chat_with_history(
    history_turns: Sequence[tuple[str, str]],
) -> tuple[ChatServices, UUID]:
    """Build services with a FakeConversations pre-seeded with ``history_turns``.

    ``history_turns`` is a list of ``(role, text)``; both roles are ``"user"`` or ``"assistant"``.
    Returns the ChatServices (with the two scripted replies LANE + answer) and the chat id.
    """
    conv = FakeConversations()
    who = Requester(org_id=ORG, user_id=UUID(USER_ID))
    chat_id = await conv.create(who)
    for role, body in history_turns:
        if role == "user":
            await conv.add_user_message(who, chat_id, MaskedText(body))
        else:
            from utinix.vault.ports import AssistantReply  # noqa: PLC0415

            await conv.add_reply(
                who,
                chat_id,
                AssistantReply(status="answered", text=MaskedText(body), citations=()),
            )
    rewrite = json.dumps({"question": QUESTION})  # the follow-up as it stands alone
    chat = await services(rewrite, LANE, answer(), messages=conv)
    chat.principal = Principal(USER_ID, ORG, frozenset({"billing"}))
    return chat, chat_id


async def test_chat_persists_user_message_and_assistant_reply_with_citations() -> None:
    """Every answered turn writes one user row and one assistant row + its citations."""
    chat, chat_id = await _chat_with_history([])
    response = await post(chat, {"content": QUESTION}, chat_id=str(chat_id))
    assert response.status_code == 200
    assert [e["type"] for e in events(response)][-1] == "message.completed"

    conv = cast("FakeConversations", chat.messages)
    who = Requester(org_id=ORG, user_id=UUID(USER_ID))
    rows = await conv.history(who, chat_id)
    assert [r.role for r in rows] == ["user", "assistant"]
    user_row = rows[0]
    assert user_row.text is not None
    assert QUESTION in user_row.text.value
    reply = rows[1]
    assert reply.status == "answered"
    assert reply.text is not None
    assert "Three times" in reply.text.value
    assert len(reply.citations) == 1
    citation: NewCitation = reply.citations[0]
    assert citation.document_version_id == VERSION


async def test_chat_passes_prior_turns_to_the_generator_prompt() -> None:
    """On a follow-up, the model sees the earlier turns in its reason-alias prompt."""
    chat, chat_id = await _chat_with_history(
        [
            ("user", "What is meter tampering?"),
            ("assistant", "It is unauthorised interference with a meter."),
        ]
    )
    response = await post(chat, {"content": QUESTION}, chat_id=str(chat_id))
    assert response.status_code == 200

    model = cast("FakeChatModel", cast("FakeGateway", chat.gateway).model)
    # The reason-alias call is the one with a non-trivial Sources block.
    reason_calls = [
        messages for _, messages, _ in model.calls if any("Sources:" in m.content for m in messages)
    ]
    assert reason_calls, "the generator should have been called"
    conversation = reason_calls[-1]
    all_content = " ".join(m.content for m in conversation)
    assert "meter tampering?" in all_content
    assert "unauthorised interference" in all_content
    # And the user/assistant roles alternate, with the current question last.
    roles = [m.role for m in conversation]
    assert roles[-1] == "user"
    assert "assistant" in roles  # at least one prior assistant turn made it in


async def test_chat_persists_refused_reply() -> None:
    """A refused answer still writes an assistant row with status=refused + refusal_reason."""
    conv = FakeConversations()
    who = Requester(org_id=ORG, user_id=UUID(USER_ID))
    chat_id = await conv.create(who)
    # Refuse by giving the model a quote not in any chunk, twice (one retry then NOT_FOUND).
    made_up = answer("the tariff for January is one rupee")
    chat = await services(LANE, made_up, made_up, messages=conv)
    chat.principal = Principal(USER_ID, ORG, frozenset({"billing"}))

    response = await post(chat, {"content": QUESTION}, chat_id=str(chat_id))
    assert response.status_code == 200
    got = events(response)
    assert got[-1]["outcome"] == "refused"
    rows = await conv.history(who, chat_id)
    assert [r.role for r in rows] == ["user", "assistant"]
    assert rows[1].status == "refused"
    assert rows[1].refusal_reason == "not_found"


async def test_frames_emits_error_and_completed_when_the_generator_crashes() -> None:
    """A bug that escapes ``run_chat_answer`` after ``message.started`` must not close
    the SSE stream silently: ``_frames`` is the last line of defence and must emit one
    ``error`` event followed by ``message.completed{refused}``. Without the fix, the
    connection closes after ``message.started`` and the UI spins forever."""

    class _FixedClock:
        def now(self) -> datetime:
            return datetime(2026, 1, 1, tzinfo=UTC)

    emitter = EventEmitter(message_id=uuid4(), clock=_FixedClock())
    started = emitter.started(model_alias="swift", assistant_id=None)

    async def broken() -> AsyncIterator[WeaveEvent]:
        yield started
        raise RuntimeError("something upstream escaped the FSM")

    frames = [frame async for frame in _frames(broken())]
    assert len(frames) >= 3
    types = [f.split("event: ", 1)[1].split("\n", 1)[0] for f in frames]
    assert types[0] == "message.started"
    assert "error" in types
    assert types[-1] == "message.completed"
    completed = frames[-1]
    assert '"outcome":"refused"' in completed


async def test_embedder_unavailable_mid_stream_emits_error_then_completed() -> None:
    chat = await _services_with(embedder=_BrokenEmbedder(ModelUnavailable("embed server down")))
    response = await post(chat, {"content": QUESTION})
    assert response.status_code == 200
    got = events(response)
    assert [e["type"] for e in got] == [
        "message.started",
        "error",
        "message.completed",
    ]
    assert got[1]["code"] == "retrieval_unavailable"
    assert got[-1]["outcome"] == "refused"


async def test_reranker_timeout_mid_stream_emits_error_then_completed() -> None:
    chat = await _services_with(reranker=_BrokenReranker(ModelTimeout("rerank timed out")))
    response = await post(chat, {"content": QUESTION})
    assert response.status_code == 200
    got = events(response)
    assert [e["type"] for e in got] == [
        "message.started",
        "error",
        "message.completed",
    ]
    assert got[1]["code"] == "retrieval_unavailable"
    assert got[-1]["outcome"] == "refused"


async def test_invalid_as_of_refuses_rather_than_answering_as_of_now() -> None:
    """#79: a lane that names a nonexistent day (Feb 30) refuses with ``as_of_invalid``.

    Before, the bad date silently became ``clock.now()`` and the user got an answer as of
    the wrong moment with no sign of the mismatch.
    """
    lane_with_bad_date = json.dumps({"lane": "policy", "as_of": "2026-02-30"})
    chat = await services(lane_with_bad_date, answer())
    response = await post(chat, {"content": QUESTION})
    assert response.status_code == 200
    got = events(response)
    assert [e["type"] for e in got] == [
        "message.started",
        "error",
        "message.completed",
    ]
    assert got[1]["code"] == "as_of_invalid"
    assert got[-1]["outcome"] == "refused"
    assert got[-1]["refusal_type"] == "not_found"


class _OneScoreReranker:
    """Rerank score ``1.0`` for every passage; lets a Hindi query clear the sufficiency gate.

    The dev reranker (``FakeReranker``) scores by word overlap with the English query, so a
    Hindi query against an English chunk scores 0 and the sufficiency gate refuses before
    the language check runs. These tests are about the language check, not retrieval.
    """

    async def rerank(
        self, query: str, passages: Sequence[str], *, top_n: int
    ) -> Sequence[RerankHit]:
        del query
        return [RerankHit(index=i, score=1.0) for i in range(min(len(passages), top_n))]


async def test_a_hindi_question_that_gets_an_english_body_regenerates_and_answers_in_hindi() -> (
    None
):
    """#76: the English prompt used to let Hindi questions get Hindi answers only by chance;
    now the FSM regenerates when the body's script does not match the question's, and the
    retry has a specific hint so the second attempt can land in the right language."""
    hindi_question = "एल्युमीनियम सीढ़ी का निरीक्षण कितनी बार होता है?"
    quote = "The penalty for meter tampering is three times the assessed energy charge"
    first_wrong = answer(quote=quote, body="Three times the assessed energy charge [1].")
    second_right = answer(
        quote=quote,
        body="मीटर छेड़छाड़ पर तीन गुना शुल्क लगाया जाता है [1]।",
    )
    chat = await _services_with(reranker=_OneScoreReranker())
    chat.gateway = FakeGateway(model=FakeChatModel(script=[LANE, first_wrong, second_right]))
    response = await post(chat, {"content": hindi_question})
    assert response.status_code == 200
    got = events(response)
    # The FSM buffers tokens until verify passes, so the user never sees the English first
    # attempt. The Hindi second attempt streams as text.delta, citation, message.completed.
    assert [e["type"] for e in got] == [
        "message.started",
        "text.delta",
        "citation",
        "message.completed",
    ]
    assert "मीटर" in got[1]["text"]  # body is in Hindi
    assert got[-1]["outcome"] == "answered"


async def test_a_hindi_question_that_never_gets_a_hindi_body_refuses_rather_than_mismatch() -> None:
    """#76: after two attempts in the wrong language the FSM refuses, so the user never
    sees an answer in a different language than the question."""
    hindi_question = "एल्युमीनियम सीढ़ी का निरीक्षण कितनी बार होता है?"
    always_english = answer(body="Three times the assessed energy charge [1].")
    chat = await _services_with(reranker=_OneScoreReranker())
    chat.gateway = FakeGateway(model=FakeChatModel(script=[LANE, always_english, always_english]))
    response = await post(chat, {"content": hindi_question})
    assert response.status_code == 200
    got = events(response)
    assert [e["type"] for e in got] == ["message.started", "message.completed"]
    assert got[-1]["outcome"] == "refused"
    assert got[-1]["refusal_type"] == "not_found"


def test_as_of_reads_dates_as_end_of_day_in_ist() -> None:
    """#79: a bare date is read as end of day in Asia/Kolkata, not UTC.

    A rule whose ``effective_from`` is 2026-04-01 00:00 IST must be excluded by "as of
    2026-03-31": the moment returned here must precede it. Before the fix, ``time.max`` in
    UTC was 05:29:59.999999 IST on 1 April — after the rule had already taken effect.
    """
    moment = as_of_time("2026-03-31", UtcClock())
    assert moment == datetime(2026, 3, 31, 23, 59, 59, 999999, tzinfo=IST)
    rule_start = datetime(2026, 4, 1, 0, 0, tzinfo=IST)
    assert moment < rule_start


def test_as_of_rejects_calendar_invalid_dates() -> None:
    """#79: ``2026-02-30`` passes the regex but has no day; refuse rather than drift to now."""
    with pytest.raises(InvalidAsOf):
        as_of_time("2026-02-30", UtcClock())
    with pytest.raises(InvalidAsOf):
        as_of_time("garbage", UtcClock())


def test_as_of_treats_a_naive_datetime_as_ist() -> None:
    """#79: a naive full datetime is read as IST — the utility's working zone."""
    moment = as_of_time("2026-04-01T09:30:00", UtcClock())
    assert moment == datetime(2026, 4, 1, 9, 30, tzinfo=IST)


def test_a_verify_failed_hint_with_refs_is_expanded_with_the_failing_refs_and_language() -> None:
    """#77: the dynamic ``verify_failed:[2, 3]`` hint names the failing refs and reminds the
    model to keep quotes in the source's language. A plain ``verify_failed`` (no refs)
    still produces a hint with the standard guidance."""
    message = _hint_message("verify_failed:[2, 3]")
    assert message is not None
    assert "[2, 3]" in message
    assert "language" in message
    plain = _hint_message("verify_failed")
    assert plain is not None
    assert "language" in plain
    # An unknown shape returns no message, so the FSM does not append garbage.
    assert _hint_message("something_else") is None
    assert _hint_message(None) is None


async def test_manifest_sources_fail_closed(tmp_path: Path) -> None:
    path = tmp_path / "sources.json"
    assert await ManifestSources(path).describe({VERSION}) == {}
    path.write_text(json.dumps({str(VERSION): {"document_id": str(DOCUMENT), "title": "T"}}))
    assert await ManifestSources(path).describe({VERSION, uuid4()}) == {
        VERSION: Source(DOCUMENT, "T")
    }


def test_general_prompt_answers_meta_and_general_questions_but_guards_utility_rules() -> None:
    """The general lane must answer greetings, general knowledge and "what can you do"
    directly, while still never stating or inventing the utility's own rules or PII."""
    prompt = _GENERAL_PROMPT.lower()
    assert "what you can do" in prompt  # may describe itself
    assert "example question" in prompt  # may offer example questions
    assert "do not deflect" in prompt
    # the guardrail survives: no utility rules/figures/PII, invented or otherwise
    assert "never state" in prompt
    assert "invent" in prompt


def test_draft_lane_is_scoped_to_the_utilitys_documents() -> None:
    """A draft request is the grounded ``draft`` lane only when it is written from the
    utility's documents; general writing falls to out_of_scope (the general responder),
    not retrieval where it would refuse not_found."""
    assert "from the utility's own documents or records" in _LANE_PROMPT
    assert "not based on the utility's documents" in _LANE_PROMPT


def test_dev_identity_is_off_unless_asked_and_complete() -> None:
    assert dev_principal_from_env({}) is None
    with pytest.raises(ValueError, match="needs"):
        dev_principal_from_env({"UTINIX_DEV_IDENTITY": "1", "UTINIX_DEV_USER": "u"})
    principal = dev_principal_from_env(
        {
            "UTINIX_DEV_IDENTITY": "1",
            "UTINIX_DEV_USER": "u",
            "UTINIX_DEV_ORG_ID": str(ORG),
            "UTINIX_DEV_GROUPS": "billing, hr",
        }
    )
    assert principal is not None
    assert principal.groups == frozenset({"billing", "hr"})


class _CountingModel(FakeChatModel):
    """Reports fixed usage per call, so the totals in message.completed are predictable (#80)."""

    async def stream(
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ChatEvent]:
        self.calls.append((alias, tuple(messages), output))
        text = self._next()
        yield TextDelta(text)
        yield Finished(
            finish_reason="stop",
            usage=Usage(prompt_tokens=10, completion_tokens=4),
            model="fake-counting",
        )


async def test_message_completed_reports_real_usage() -> None:
    """#80: input_tokens is no longer 0 and output_tokens is not the answer's character count.
    The totals are what the models reported, across the classifier call and the generator call."""
    chat = await services(LANE, answer())
    chat.gateway = FakeGateway(model=_CountingModel([LANE, answer()]))
    response = await post(chat, {"content": QUESTION})
    completed = events(response)[-1]
    assert completed["outcome"] == "answered"
    # two model calls (lane + generator), each reporting (10, 4)
    assert completed["usage"] == {"input_tokens": 20, "output_tokens": 8}
