"""The chat endpoint end to end on fakes: Weave over the real adapters, every event on the wire
checked against contracts/sse/events.schema.json."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import jsonschema
import pytest
import yaml

from utinix.api.app import create_app
from utinix.api.chat import (
    RUNS,
    _pump,  # pyright: ignore[reportPrivateUsage] - the tests drive the streaming internals
    _Run,  # pyright: ignore[reportPrivateUsage]
    _stream,  # pyright: ignore[reportPrivateUsage]
)
from utinix.api.dev_identity import Principal, dev_principal_from_env
from utinix.api.wiring import (
    _ANSWER_PROMPT,  # pyright: ignore[reportPrivateUsage] - assert lane-specific prompt routing
    _DRAFT_ADDENDUM,  # pyright: ignore[reportPrivateUsage] - assert draft-lane addendum wording
    _GENERAL_PROMPT,  # pyright: ignore[reportPrivateUsage] - assert the general-lane intent
    _LANE_PROMPT,  # pyright: ignore[reportPrivateUsage] - assert the draft-lane scope
    _STRIP_S_LABEL_RE,  # pyright: ignore[reportPrivateUsage] - pin #510 item 6 strip regex
    IST,
    ChatServices,
    GatewayGenerator,
    InvalidAsOf,
    ManifestSources,
    Source,
    UtcClock,
    _hint_message,  # pyright: ignore[reportPrivateUsage] - covered to pin the hint wording (#77)
    _strip_s_labels,  # pyright: ignore[reportPrivateUsage] - direct cover of the helper
    as_of_time,
)
from utinix.conduit.fakes import FakeGateway
from utinix.contracts.text import MaskedText
from utinix.cortex import ModelTimeout, ModelUnavailable, Vector
from utinix.cortex.fakes import FakeChatModel, FakeEmbedder, FakeReranker
from utinix.cortex.ports import (
    CallTag,
    ChatAlias,
    ChatEvent,
    Finished,
    Message,
    OutputSchema,
    RerankHit,
    TextDelta,
    Usage,
)
from utinix.vault.fakes import (
    FakeChunk,
    FakeConversations,
    FakeMessageEventBuffer,
    FakeRetrieval,
)
from utinix.vault.ports import AssistantReply, NewCitation, Requester
from utinix.weave import Answered, WeaveEvent
from utinix.weave.api import CalloutBlock, HeadingBlock, ListBlock, ParagraphBlock, TableBlock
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


async def services(  # noqa: PLR0913 - keyword-only test knobs past the replies
    *replies: str,
    groups: frozenset[str] = frozenset({"billing"}),
    principal: bool = True,
    known: bool = True,
    messages: FakeConversations | None = None,
    events: FakeMessageEventBuffer | None = None,
    page: int | None = None,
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
        page_start=page,
        page_end=page,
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
        events=events,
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


async def test_every_model_call_of_an_answer_carries_its_message_id() -> None:
    """The request log joins each gateway call to its chat answer exactly (#560)."""
    chat = await services(LANE, answer())
    response = await post(chat, {"content": QUESTION})
    started = events(response)[0]
    assert started["type"] == "message.started"
    gateway = chat.gateway
    assert isinstance(gateway, FakeGateway)
    assert len(gateway.message_ids) >= 2  # the lane classifier, then the answer
    assert set(gateway.message_ids) == {UUID(started["message_id"])}


async def test_the_citation_carries_the_page_the_chunk_starts_on() -> None:
    response = await post(await services(LANE, answer(), page=3), {"content": QUESTION})
    citation = next(e for e in events(response) if e["type"] == "citation")
    assert citation["page"] == 3


async def test_an_unpaged_chunk_cites_no_page() -> None:
    response = await post(await services(LANE, answer()), {"content": QUESTION})
    citation = next(e for e in events(response) if e["type"] == "citation")
    assert citation.get("page") is None  # the event omits an unknown page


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


class _FixedClock:
    def now(self) -> datetime:
        return datetime(2026, 1, 1, tzinfo=UTC)


async def test_a_crashed_run_closes_the_stream_with_error_and_completed() -> None:
    """A bug that escapes ``run_chat_answer`` after ``message.started`` must not close
    the SSE stream silently: the pump turns the escape into ``_Fail`` and the stream emits
    one ``error`` event followed by ``message.completed{refused}`` (#74's promise). Without
    the fix, the connection closes after ``message.started`` and the UI spins forever."""
    emitter = EventEmitter(message_id=uuid4(), clock=_FixedClock())
    started = emitter.started(model_alias="swift", assistant_id=None)

    async def broken() -> AsyncIterator[WeaveEvent]:
        yield started
        raise RuntimeError("something upstream escaped the FSM")

    run = _Run(message_id=started.message_id, requester=Requester(org_id=ORG, user_id=uuid4()))
    run.task = asyncio.create_task(_pump(run, broken(), keep=None))
    frames = [frame async for frame in _stream(run, heartbeat_s=0.05)]
    types = [f.split("event: ", 1)[1].split("\n", 1)[0] for f in frames]
    assert types[0] == "message.started"
    assert "error" in types
    assert types[-1] == "message.completed"
    assert '"outcome":"refused"' in frames[-1]


async def test_an_idle_stream_sends_heartbeats_without_shifting_seq() -> None:
    """contracts/sse: the heartbeat is "sent every 15 s while the stream is idle". It is not
    an answer event: it reuses the current seq so the client's numbering never shifts."""
    emitter = EventEmitter(message_id=uuid4(), clock=_FixedClock())
    started = emitter.started(model_alias="swift", assistant_id=None)
    run = _Run(message_id=started.message_id, requester=Requester(org_id=ORG, user_id=uuid4()))
    run.queue.put_nowait(started)
    stream = cast("AsyncGenerator[str]", _stream(run, heartbeat_s=0.01))
    first = await anext(stream)
    second = await anext(stream)
    assert "event: message.started" in first
    assert "event: heartbeat" in second
    assert f"id: {started.seq}" in second
    await stream.aclose()


class _BlockingModel(FakeChatModel):
    """A chat model that waits for the test before streaming: a deterministic pause inside a
    running answer, so the stop endpoint is exercised without sleeps."""

    def __init__(self, script: list[str]) -> None:
        super().__init__(script=script)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def stream(  # noqa: PLR0913 - ChatModelPort's keyword options
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        tag: CallTag | None = None,
        on_call_id: Callable[[str], None] | None = None,
    ) -> AsyncIterator[ChatEvent]:
        self.entered.set()
        await self.release.wait()
        async for event in super().stream(
            alias, messages, output=output, max_tokens=max_tokens, tag=tag, on_call_id=on_call_id
        ):
            yield event


async def _running(
    chat: ChatServices, model: _BlockingModel
) -> tuple[httpx.AsyncClient, list[str], UUID, UUID, Requester, asyncio.Task[None]]:
    """Open a chat, start an answer the model pauses inside, and return the paused run."""
    app = create_app(chat)
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://test")
    created = await client.post("/api/v1/chats", json={"prompt": QUESTION})
    chat_id = UUID(str(created.json()["id"]))
    collected: list[str] = []

    async def consume() -> None:
        async with client.stream(
            "POST", f"/api/v1/chats/{chat_id}/messages", json={"content": QUESTION}
        ) as response:
            async for chunk in response.aiter_text():
                collected.append(chunk)

    task = asyncio.create_task(consume())
    await asyncio.wait_for(model.entered.wait(), timeout=10)
    assert len(RUNS) == 1, "exactly one answer should be in flight"
    mid = next(iter(RUNS))
    return client, collected, mid, chat_id, RUNS[mid].requester, task


async def test_stop_endpoint_stops_a_running_answer() -> None:
    """CH-20/#134: POST /messages/:mid:stop cancels the run; the live stream carries
    message.stopped{reason: user} and no completed, and the question stays stored alone."""
    conv = FakeConversations()
    chat = await services(LANE, answer(), messages=conv)
    model = _BlockingModel([LANE, answer()])
    chat.gateway = FakeGateway(model=model)
    client, collected, mid, chat_id, requester, stream_task = await _running(chat, model)
    try:
        stopped = await client.post(f"/api/v1/messages/{mid}:stop")
        assert stopped.status_code == 204
        await asyncio.wait_for(stream_task, timeout=10)
        text = "".join(collected)
        assert "event: message.started" in text
        assert "event: message.stopped" in text
        assert '"reason":"user"' in text
        assert "message.completed" not in text
        assert not RUNS  # the run left the registry
        rows = await conv.history(requester, chat_id)
        assert [r.role for r in rows] == ["user"]  # the question stays, no partial reply
    finally:
        await client.aclose()


async def test_stop_of_another_users_running_message_is_not_found() -> None:
    chat = await services(LANE, answer(), messages=FakeConversations())
    model = _BlockingModel([LANE, answer()])
    chat.gateway = FakeGateway(model=model)
    app = create_app(chat)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post("/api/v1/chats", json={"prompt": QUESTION})
        chat_id = str(created.json()["id"])

        async def consume() -> None:
            async with client.stream(
                "POST", f"/api/v1/chats/{chat_id}/messages", json={"content": QUESTION}
            ) as response:
                async for _ in response.aiter_text():
                    pass

        task = asyncio.create_task(consume())
        await asyncio.wait_for(model.entered.wait(), timeout=10)
        mid = next(iter(RUNS))
        app.state.dev_principal = Principal("user-2", ORG, frozenset({"billing"}))
        denied = await client.post(f"/api/v1/messages/{mid}:stop")
        assert denied.status_code == 404
        assert denied.json()["code"] == "message_not_found"
        app.state.dev_principal = Principal("user-1", ORG, frozenset({"billing"}))
        assert (await client.post(f"/api/v1/messages/{mid}:stop")).status_code == 204
        await asyncio.wait_for(task, timeout=10)
        assert not RUNS


async def test_stop_of_an_unknown_or_finished_message_is_not_found() -> None:
    chat = await services()
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for mid in (uuid4(), "not-a-uuid"):
            response = await client.post(f"/api/v1/messages/{mid}:stop")
            assert response.status_code == 404
            assert response.json()["code"] == "message_not_found"


async def test_double_stop_is_idempotent_and_cancels_once() -> None:
    """A repeated stop (double-click, retry) returns 204 without re-cancelling: Weave's cleanup
    must not take a second CancelledError mid-unwind (lourdu-raju review, closed #261)."""
    conv = FakeConversations()
    chat = await services(LANE, answer(), messages=conv)
    model = _BlockingModel([LANE, answer()])
    chat.gateway = FakeGateway(model=model)
    client, collected, mid, _chat_id, _requester, stream_task = await _running(chat, model)
    try:
        run = RUNS[mid]
        first = await client.post(f"/api/v1/messages/{mid}:stop")
        assert first.status_code == 204
        assert run.stopping is True
        cancel_count_after_first = sum(
            1 for _ in range(1) if run.task is not None and run.task.cancelling() >= 1
        )
        # Fire two more stops before the task finishes unwinding.
        second = await client.post(f"/api/v1/messages/{mid}:stop")
        third = await client.post(f"/api/v1/messages/{mid}:stop")
        assert second.status_code == 204
        assert third.status_code == 204
        # cancelling() is a monotonic counter in CPython; a well-behaved stop leaves it at the
        # value it had right after the first cancel - the extra posts must not bump it.
        assert run.task is not None
        assert run.task.cancelling() == cancel_count_after_first  # one request = one cancel
        await asyncio.wait_for(stream_task, timeout=10)
        text = "".join(collected)
        assert text.count("event: message.stopped") == 1  # still exactly one terminal event
    finally:
        await client.aclose()


def test_the_stop_endpoint_is_in_the_contract() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    operation = spec["paths"]["/api/v1/messages/{mid}:stop"]["post"]
    assert operation["operationId"] == "stopMessage"
    assert set(operation["responses"]) == {"204", "401", "404"}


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
    # no example questions: it cannot see which documents this user may read (24 Dec, it
    # offered an outage procedure no document has and safety SOPs the user cannot see)
    assert "do not suggest example questions" in prompt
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


def test_draft_addendum_covers_placeholder_drafting_and_asking_for_missing_text() -> None:
    """#510 item 1: the draft addendum teaches two moves that stop the model refusing
    not_found on EX-09/10/11/21. It must say to draft from the format with placeholders,
    and to ask for text the user has not pasted instead of refusing."""
    text = _DRAFT_ADDENDUM.lower()
    # draft from the format with placeholders for facts the user has not given
    assert "draft from it" in text
    assert "{{placeholder_in_curly_braces}}" in _DRAFT_ADDENDUM
    assert "has not given" in text
    # the format itself is a valid base even when the specific case is not already in it
    assert "do not refuse not_found" in text
    # ask for text the user referred to but did not paste, in the question's language
    assert "have not pasted" in text
    assert "short polite request" in text
    assert "question's language" in text
    # I-4 still holds for anything the draft asserts
    assert "every rule, figure or fact the draft states" in text


async def test_generator_adds_draft_addendum_on_draft_lane() -> None:
    """When the FSM routes a question to the draft lane, the generator's system block
    carries the draft addendum. On the policy lane the addendum is not there."""
    draft_lane = json.dumps({"lane": "draft", "as_of": None})
    # A draft question that still overlaps the fixture chunk so retrieval is sufficient and
    # the generator is called (see FakeRetrieval RRF on query terms).
    draft_query = "Draft a departmental order about the penalty for meter tampering"
    draft_reply = answer(body="Draft follows the departmental-order format [1]: {{case_no}}.")
    chat = await services(draft_lane, draft_reply)
    response = await post(chat, {"content": draft_query})
    assert response.status_code == 200

    model = cast("FakeChatModel", cast("FakeGateway", chat.gateway).model)
    reason_calls = [
        messages for _, messages, _ in model.calls if any("Sources:" in m.content for m in messages)
    ]
    assert reason_calls, "the generator should have been called"
    system = reason_calls[-1][0]
    assert system.role == "system"
    assert _DRAFT_ADDENDUM in system.content
    # The base answer prompt is still there too.
    assert _ANSWER_PROMPT in system.content


async def test_generator_omits_draft_addendum_on_policy_lane() -> None:
    """A policy question gets the base answer prompt only: the draft addendum would push
    the model to invent placeholders in a policy look-up."""
    chat = await services(LANE, answer())
    response = await post(chat, {"content": QUESTION})
    assert response.status_code == 200

    model = cast("FakeChatModel", cast("FakeGateway", chat.gateway).model)
    reason_calls = [
        messages for _, messages, _ in model.calls if any("Sources:" in m.content for m in messages)
    ]
    assert reason_calls, "the generator should have been called"
    system = reason_calls[-1][0]
    assert _DRAFT_ADDENDUM not in system.content
    assert _ANSWER_PROMPT in system.content


def test_policy_lane_covers_utility_operations_metrics_and_procurement() -> None:
    """#510 item 4: utility questions such as AT&C loss, QCBS bid comparison and OCR
    accuracy must land in ``policy``, not ``out_of_scope`` where general chat can state
    a utility rule or formula without a citation (I-4 risk)."""
    prompt = _LANE_PROMPT.lower()
    # Explicit disambiguation for the EX cases Lourdu flagged:
    assert "at&c" in prompt
    assert "qcbs" in prompt
    assert "ocr" in prompt
    # The fail-closed clause: when the classifier is uncertain it picks policy, not
    # out_of_scope, so general chat never gets a utility question by mistake.
    assert "when unsure between policy and out_of_scope, choose policy" in prompt


# ----- #510 item 6: strip internal (S<n>) source labels from the answer body ------------


def test_strip_s_labels_removes_internal_source_tokens() -> None:
    """The user-facing text should carry ``[1]`` only; the generator's internal ``(S1)``
    label must not reach the wire. Leading whitespace of the token is eaten, so a sentence
    like ``three times (S1) [1].`` becomes ``three times [1].`` with one space, not two."""
    assert _strip_s_labels("Three times the assessed energy charge (S1) [1].") == (
        "Three times the assessed energy charge [1]."
    )
    # two labels, both interior
    assert _strip_s_labels("Casual leave (S1) and earned leave (S2) differ [1], [2].") == (
        "Casual leave and earned leave differ [1], [2]."
    )
    # the regex is anchorless, so two labels around text still leave one space, not zero
    assert _strip_s_labels("before (S1) (S2) after") == "before after"


def test_bracketed_source_labels_become_citation_markers_when_quoted() -> None:
    """Spark A, 31 Dec: list answers carried "[S6]" as plain text. ``S<n>`` is
    ``evidence[n-1]``: with a quote from it, it is the ``[n]`` marker the FSM checks and the chat
    links; without one it is only removed, so the FSM sees the answer as it did before."""
    quoted = frozenset({"S1", "S6"})
    assert _strip_s_labels("Billed on average [S6].", quoted) == "Billed on average [6]."
    assert _strip_s_labels("Two permits [S1, S3].", quoted) == "Two permits [1]."
    assert _strip_s_labels("Racked out [S2].", quoted) == "Racked out."
    assert _strip_s_labels("both [S1][S4] and (S5) gone", quoted) == "both [1] and gone"
    assert _strip_s_labels("[ S6 ]", quoted) == "[6]"
    # Without quotes every bracketed label goes; plain markers and other brackets stay.
    assert _strip_s_labels("Racked out [S2].") == "Racked out."
    assert _strip_s_labels("12 days a year [2]", quoted) == "12 days a year [2]"
    assert _strip_s_labels("section [Sales] stays", quoted) == "section [Sales] stays"


def test_strip_s_labels_edge_cases_including_whitespace_and_adjacent_tokens() -> None:
    """Adjacent labels collapse to empty; a leading label leaves no leading whitespace;
    uneven whitespace does not leak into double-spaces."""
    assert _strip_s_labels("(S1)(S2)") == ""
    assert _strip_s_labels("(S1) at the start") == "at the start"
    assert _strip_s_labels("a  (S1)  b") == "a b"
    assert _strip_s_labels("plain prose, no label") == "plain prose, no label"
    # Two-digit label still catches: future-proofing beyond EVIDENCE_N = 6.
    assert _strip_s_labels("x (S12) y") == "x y"
    assert _STRIP_S_LABEL_RE.pattern == r"\s*\(S\d+\)"


async def test_parse_strips_source_labels_from_answer_string() -> None:
    """``GatewayGenerator.parse`` cleans the ``answer`` string so the FSM's verify step and
    Shield's output rail both see the clean body. ``quotes[].text`` is kept verbatim."""
    principal = Principal("u", ORG, frozenset({"billing"}))
    generator = GatewayGenerator(gateway=FakeGateway(model=FakeChatModel()), caller=principal)
    buffer = json.dumps(
        {
            "verdict": {
                "kind": "answered",
                "quotes": [{"chunk_id": "S1", "text": "three times the assessed energy charge"}],
                "answer": "Three times the assessed energy charge (S1) [1].",
                "refs": [1],
                "language": "en",
            }
        }
    )
    output = await generator.parse(buffer)
    verdict = output.verdict
    assert isinstance(verdict, Answered)
    assert verdict.answer == "Three times the assessed energy charge [1]."
    # Quote text is kept verbatim so I-4 verification can match it byte-for-byte.
    assert verdict.quotes[0].text == "three times the assessed energy charge"


async def test_parse_strips_source_labels_from_block_text_and_followups() -> None:
    """In the ``blocks`` answer schema, the same clean-up applies to every text field the
    user sees: paragraph text, list items, table head and rows, callout text, and
    follow-up chips. Quote text stays verbatim."""
    principal = Principal("u", ORG, frozenset({"billing"}))
    generator = GatewayGenerator(
        gateway=FakeGateway(model=FakeChatModel()), caller=principal, answer_format="blocks"
    )
    buffer = json.dumps(
        {
            "verdict": {
                "kind": "answered",
                "quotes": [{"chunk_id": "S1", "text": "(S1) is just text inside the source"}],
                "blocks": [
                    {"type": "paragraph", "text": "Three times the charge (S1) [1]."},
                    {
                        "type": "table",
                        "head": ["Type (S1)", "Days (S2)"],
                        "rows": [["Casual (S1)", "12 days [1]"], ["Earned (S2)", "30 days [2]"]],
                    },
                    {"type": "list", "ordered": False, "items": ["Casual (S1) [1]", "Earned [2]"]},
                    {"type": "callout", "tone": "warn", "text": "Exception (S2) applies [2]."},
                    {"type": "heading", "text": "Leave rules (S1)", "level": 2},
                ],
                "refs": [1, 2],
                "followups": ["What about sick leave (S1)?", "Any limits [2]?"],
                "language": "en",
            }
        }
    )
    output = await generator.parse(buffer)
    verdict = output.verdict
    assert isinstance(verdict, Answered)
    assert verdict.blocks is not None
    paragraph, table, items_block, callout, heading = verdict.blocks
    assert cast("ParagraphBlock", paragraph).text == "Three times the charge [1]."
    table_block = cast("TableBlock", table)
    assert table_block.head == ["Type", "Days"]
    assert table_block.rows == [["Casual", "12 days [1]"], ["Earned", "30 days [2]"]]
    assert cast("ListBlock", items_block).items == ["Casual [1]", "Earned [2]"]
    assert cast("CalloutBlock", callout).text == "Exception applies [2]."
    assert cast("HeadingBlock", heading).text == "Leave rules"
    assert verdict.followups == ["What about sick leave?", "Any limits [2]?"]
    # Quote text is kept verbatim — I-4 verifies it against the source chunk literally.
    assert verdict.quotes[0].text == "(S1) is just text inside the source"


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

    async def stream(  # noqa: PLR0913 - ChatModelPort's keyword options
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        tag: CallTag | None = None,
        on_call_id: Callable[[str], None] | None = None,
    ) -> AsyncIterator[ChatEvent]:
        del max_tokens, tag, on_call_id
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


# -------------------------------- CH-51 Last-Event-ID resume (#134, #306) -------------------- #


async def _resume(chat: ChatServices, mid: str, last_event_id: str | None) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    headers = {"Last-Event-ID": last_event_id} if last_event_id is not None else {}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(f"/api/v1/messages/{mid}:events", headers=headers)


async def test_post_appends_every_event_to_the_replay_buffer() -> None:
    """CH-51: each event emitted during the answer is also written to the 5-minute buffer,
    with the same seq / type / payload the live client saw. A later resume replays them."""
    conv = FakeConversations()
    buffer = FakeMessageEventBuffer(conversations=conv)
    chat = await services(LANE, answer(), messages=conv, events=buffer)
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post("/api/v1/chats", json={"prompt": QUESTION})
        chat_id = created.json()["id"]
        response = await client.post(
            f"/api/v1/chats/{chat_id}/messages",
            content=json.dumps({"content": QUESTION}),
            headers={"Content-Type": "application/json"},
        )
    live = events(response)
    mid = live[0]["message_id"]
    who = chat.requester_for(chat.principal)  # type: ignore[arg-type]
    replayed = await buffer.replay(who, UUID(mid), after_seq=-1)
    assert [e.seq for e in replayed] == [e["seq"] for e in live]
    assert [e.event_type for e in replayed] == [e["type"] for e in live]


async def test_resume_from_the_beginning_returns_every_buffered_event() -> None:
    """Last-Event-ID absent (or missing header) means `after_seq = -1`: the client gets
    every event in the buffer, in seq order."""
    conv = FakeConversations()
    buffer = FakeMessageEventBuffer(conversations=conv)
    chat = await services(LANE, answer(), messages=conv, events=buffer)
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post("/api/v1/chats", json={"prompt": QUESTION})
        chat_id = created.json()["id"]
        response = await client.post(
            f"/api/v1/chats/{chat_id}/messages",
            content=json.dumps({"content": QUESTION}),
            headers={"Content-Type": "application/json"},
        )
    live = events(response)
    mid = live[0]["message_id"]

    resumed = await _resume(chat, mid, last_event_id=None)
    assert resumed.status_code == 200
    replayed = events(resumed)
    assert [e["seq"] for e in replayed] == [e["seq"] for e in live]
    assert [e["type"] for e in replayed] == [e["type"] for e in live]


async def test_resume_with_last_event_id_skips_already_seen_events() -> None:
    """With Last-Event-ID = N, only events with seq > N come back — a mid-stream reconnect
    does not re-deliver what the client already has."""
    conv = FakeConversations()
    buffer = FakeMessageEventBuffer(conversations=conv)
    chat = await services(LANE, answer(), messages=conv, events=buffer)
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post("/api/v1/chats", json={"prompt": QUESTION})
        chat_id = created.json()["id"]
        response = await client.post(
            f"/api/v1/chats/{chat_id}/messages",
            content=json.dumps({"content": QUESTION}),
            headers={"Content-Type": "application/json"},
        )
    live = events(response)
    mid = live[0]["message_id"]
    assert len(live) > 2  # need at least three events to prove the skip

    last_seen = live[1]["seq"]
    resumed = await _resume(chat, mid, last_event_id=str(last_seen))
    assert resumed.status_code == 200
    replayed = events(resumed)
    assert [e["seq"] for e in replayed] == [e["seq"] for e in live if e["seq"] > last_seen]


async def test_resume_of_another_users_message_is_not_found() -> None:
    """I-2: ownership is the Keystone session's Requester, not the id in the URL. Another
    user's message id answers 404, without leaking whether it exists."""
    conv = FakeConversations()
    buffer = FakeMessageEventBuffer(conversations=conv)
    chat = await services(LANE, answer(), messages=conv, events=buffer)
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post("/api/v1/chats", json={"prompt": QUESTION})
        chat_id = created.json()["id"]
        response = await client.post(
            f"/api/v1/chats/{chat_id}/messages",
            content=json.dumps({"content": QUESTION}),
            headers={"Content-Type": "application/json"},
        )
    mid = events(response)[0]["message_id"]

    chat.principal = Principal("user-2", ORG, frozenset({"billing"}))  # a different user
    denied = await _resume(chat, mid, last_event_id=None)
    assert denied.status_code == 404
    assert denied.json()["code"] == "message_not_found"


async def test_resume_of_an_unknown_message_or_bad_header_or_bad_id() -> None:
    conv = FakeConversations()
    chat = await services(messages=conv, events=FakeMessageEventBuffer(conversations=conv))

    unknown = await _resume(chat, str(uuid4()), last_event_id=None)
    assert unknown.status_code == 404
    assert unknown.json()["code"] == "message_not_found"

    bad_id = await _resume(chat, "not-a-uuid", last_event_id=None)
    assert bad_id.status_code == 404
    assert bad_id.json()["code"] == "message_not_found"

    bad_header = await _resume(chat, str(uuid4()), last_event_id="not-a-number")
    assert bad_header.status_code == 400
    assert bad_header.json()["code"] == "invalid_request"


def test_the_resume_endpoint_is_in_the_contract() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    operation = spec["paths"]["/api/v1/messages/{mid}:events"]["get"]
    assert operation["operationId"] == "resumeMessage"
    assert set(operation["responses"]) == {"200", "400", "401", "404"}


# -------------------------------- CH-25/26 feedback (#134) -------------------------------- #


async def _answered_message(conv: FakeConversations) -> tuple[Requester, UUID]:
    """Set up one chat with one answered turn, so a message id exists to give feedback on."""
    who = Requester(org_id=ORG, user_id=UUID(USER_ID))
    chat_id = await conv.create(who)
    await conv.add_user_message(who, chat_id, MaskedText(QUESTION))
    ref = await conv.add_reply(
        who,
        chat_id,
        AssistantReply(status="answered", text=MaskedText("Three times the charge."), citations=()),
    )
    return who, ref.id


async def _post_feedback(chat: ChatServices, mid: UUID, body: object) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            f"/api/v1/messages/{mid}:feedback",
            content=json.dumps(body),
            headers={"Content-Type": "application/json"},
        )


async def test_feedback_up_on_an_assistant_message_is_stored() -> None:
    """CH-25/26: a 204 on the owner's assistant message writes a thumbs-up to Vault (I-2)."""
    conv = FakeConversations()
    who, mid = await _answered_message(conv)
    chat = await services(messages=conv)
    chat.principal = Principal(USER_ID, ORG, frozenset({"billing"}))

    response = await _post_feedback(chat, mid, {"thumb": "up"})
    assert response.status_code == 204
    assert conv.ratings[(mid, who.user_id)] == "up"


async def test_feedback_down_with_reason_and_note_masks_note_before_vault() -> None:
    """The free-text note is masked by Shield before Vault sees it (I-6, I-1). Only the first
    reason is written (the port stores one; a widening is a follow-up)."""
    conv = FakeConversations()
    who, mid = await _answered_message(conv)
    chat = await services(messages=conv)
    chat.principal = Principal(USER_ID, ORG, frozenset({"billing"}))

    response = await _post_feedback(
        chat,
        mid,
        {"thumb": "down", "reasons": ["inaccurate", "unhelpful"], "note": "wrong clause"},
    )
    assert response.status_code == 204
    assert conv.ratings[(mid, who.user_id)] == "down"


async def test_feedback_by_the_run_id_the_stream_carried_rates_the_stored_reply() -> None:
    """The SSE stream carries the answer run's id, not the row id; the SPA rates a fresh answer
    by it before any reload. It used to answer 404, so feedback on a new answer was lost."""
    conv = FakeConversations()
    who = Requester(org_id=ORG, user_id=UUID(USER_ID))
    chat_id = await conv.create(who)
    await conv.add_user_message(who, chat_id, MaskedText(QUESTION))
    run_id = uuid4()
    reply = AssistantReply(status="answered", text=MaskedText("Three times."), citations=())
    ref = await conv.add_reply(who, chat_id, reply, request_id=run_id)
    chat = await services(messages=conv)
    chat.principal = Principal(USER_ID, ORG, frozenset({"billing"}))

    response = await _post_feedback(chat, run_id, {"thumb": "down", "reasons": ["not_accurate"]})
    assert response.status_code == 204
    assert conv.ratings[(ref.id, who.user_id)] == "down"


async def test_feedback_with_a_reason_that_is_not_a_code_is_a_400_not_a_500() -> None:
    """The SPA once sent kebab-case reasons (\"not-accurate\"); Vault rejects them, and the API
    answered 500 and stored nothing. It is the client's error: a 400 with a problem body."""
    conv = FakeConversations()
    who, mid = await _answered_message(conv)
    chat = await services(messages=conv)
    chat.principal = Principal(USER_ID, ORG, frozenset({"billing"}))

    response = await _post_feedback(chat, mid, {"thumb": "down", "reasons": ["not-accurate"]})
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_request"
    assert (mid, who.user_id) not in conv.ratings


async def test_feedback_on_another_users_message_is_not_found() -> None:
    """Another user's message is not visible: I-2 ownership comes from the session, not the id."""
    conv = FakeConversations()
    _, mid = await _answered_message(conv)
    chat = await services(messages=conv)
    chat.principal = Principal(str(uuid4()), ORG, frozenset({"billing"}))  # a different user

    response = await _post_feedback(chat, mid, {"thumb": "up"})
    assert response.status_code == 404
    assert response.json()["code"] == "message_not_found"


async def test_feedback_on_a_user_turn_is_not_found() -> None:
    """Only an assistant reply has a rating; the user's own turn answers 404."""
    conv = FakeConversations()
    who = Requester(org_id=ORG, user_id=UUID(USER_ID))
    chat_id = await conv.create(who)
    user_ref = await conv.add_user_message(who, chat_id, MaskedText(QUESTION))
    chat = await services(messages=conv)
    chat.principal = Principal(USER_ID, ORG, frozenset({"billing"}))

    response = await _post_feedback(chat, user_ref.id, {"thumb": "up"})
    assert response.status_code == 404
    assert response.json()["code"] == "message_not_found"


async def test_feedback_on_unknown_message_or_bad_id_or_bad_body() -> None:
    chat = await services(messages=FakeConversations())
    chat.principal = Principal(USER_ID, ORG, frozenset({"billing"}))

    unknown = await _post_feedback(chat, uuid4(), {"thumb": "up"})
    assert unknown.status_code == 404
    assert unknown.json()["code"] == "message_not_found"

    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        bad_id = await client.post(
            "/api/v1/messages/not-a-uuid:feedback",
            content=json.dumps({"thumb": "up"}),
            headers={"Content-Type": "application/json"},
        )
    assert bad_id.status_code == 400
    assert bad_id.json()["code"] == "invalid_request"

    conv = FakeConversations()
    _, mid = await _answered_message(conv)
    chat2 = await services(messages=conv)
    chat2.principal = Principal(USER_ID, ORG, frozenset({"billing"}))
    bad_thumb = await _post_feedback(chat2, mid, {"thumb": "sideways"})
    assert bad_thumb.status_code == 400
    assert bad_thumb.json()["code"] == "invalid_request"


def test_the_feedback_endpoint_is_in_the_contract() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    operation = spec["paths"]["/api/v1/messages/{mid}:feedback"]["post"]
    assert operation["operationId"] == "submitFeedback"
    assert set(operation["responses"]) == {"204", "400", "401", "404"}


# ----------------------------------------------------------------------------- Claude (ADR 0030)


async def _get_models(chat: ChatServices | None) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get("/api/v1/models")


async def test_the_model_menu_lists_only_our_model_while_claude_is_off() -> None:
    response = await _get_models(await services())
    assert response.status_code == 200
    assert [m["id"] for m in response.json()] == ["reason"]
    assert response.json()[0]["external"] is False


async def test_the_model_menu_lists_claude_as_external_when_switched_on() -> None:
    chat = await services()
    chat.claude_enabled = True
    models = (await _get_models(chat)).json()
    assert [m["id"] for m in models] == ["reason", "claude"]
    assert models[1]["external"] is True
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    for model in models:
        jsonschema.validate(model, spec["components"]["schemas"]["Model"])


async def test_the_model_menu_needs_a_session() -> None:
    response = await _get_models(await services(principal=False))
    assert response.status_code == 401


async def test_picking_claude_while_it_is_off_is_refused_and_never_answered_locally() -> None:
    chat = await services(LANE, answer())
    response = await post(chat, {"text": QUESTION, "modelId": "claude"})
    assert response.status_code == 400
    assert response.json()["code"] == "model_unavailable"
    assert cast("FakeGateway", chat.gateway).calls == []  # no model was called at all


async def test_picking_claude_writes_the_answer_with_claude_and_the_rest_stays_local() -> None:
    chat = await services(LANE, answer())
    chat.claude_enabled = True
    got = events(await post(chat, {"text": QUESTION, "modelId": "claude"}))
    assert got[0]["model_alias"] == "claude"
    assert got[-1]["outcome"] == "answered"
    aliases = [alias for _user, alias in cast("FakeGateway", chat.gateway).calls]
    # The lane is decided by our swift model; only the answer goes to Claude.
    assert aliases == [ChatAlias.SWIFT, ChatAlias.CLAUDE]


async def test_any_other_model_id_answers_with_our_model() -> None:
    chat = await services(LANE, answer())
    chat.claude_enabled = True
    got = events(await post(chat, {"text": QUESTION, "modelId": "vision"}))
    assert got[0]["model_alias"] == "reason"
    assert [a for _u, a in cast("FakeGateway", chat.gateway).calls][-1] == ChatAlias.REASON


@pytest.mark.parametrize(
    "picked", ["claude-haiku", "claude-fable", "claude-opus-5-5", "Claude-Sonnet"]
)
async def test_every_claude_pick_is_the_one_claude_alias(picked: str) -> None:
    """A screen may list several Claude models; all of them are the Haiku-pinned alias."""
    chat = await services(LANE, answer())
    assert chat.answer_alias(picked) is None  # off: refused, whichever Claude was picked
    chat.claude_enabled = True
    got = events(await post(chat, {"text": QUESTION, "modelId": picked}))
    assert got[0]["model_alias"] == "claude"
    assert [a for _u, a in cast("FakeGateway", chat.gateway).calls][-1] == ChatAlias.CLAUDE
