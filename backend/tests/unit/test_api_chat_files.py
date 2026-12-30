"""Chat files on fakes: attaching (Lens flow only), listing and removing; and the answer path
searching a chat's own files, labelled as the user's, timed in Pulse.

The Postgres side (row-level security, the worker functions) is
tests/integration/test_postgres_chat_files.py."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import AsyncIterator, Mapping, Sequence
from uuid import UUID, uuid4

import httpx
import yaml

from tests.unit.test_api_chat import ORG, services
from tests.unit.test_api_chats import REPO
from utinix.api.app import create_app
from utinix.api.chat import timed_answer
from utinix.api.dev_identity import Principal
from utinix.api.wiring import (
    CHAT_FILE_WHOLE_K,
    EVIDENCE_N,
    UPLOAD_LANES,
    UPLOAD_TITLE,
    ChatServices,
    FileFlow,
    VaultRetriever,
    VaultUserFiles,
)
from utinix.contracts.text import MaskedText
from utinix.pulse import METRICS
from utinix.vault.fakes import FakeAttachmentRepository, FakeChatFileStore, FakeConversations
from utinix.vault.ports import AssistantReply, ChatFileChunk, NewCitation, UploadedFile
from utinix.weave import Lane, WeaveEvent
from utinix.weave.internal.clock import SystemClock
from utinix.weave.internal.events import EventEmitter

VEC = (1.0,) + (0.0,) * 1023  # as stored; the cortex fake queries with 16 dimensions


async def _world(
    flow: FileFlow = "lens", upload: Mapping[str, object] | None = None
) -> tuple[ChatServices, FakeChatFileStore, UUID]:
    base = await services()
    assert base.principal is not None
    attachments = FakeAttachmentRepository()
    files = FakeChatFileStore(attachments)
    chat = dataclasses.replace(base, file_flow=flow, attachments=attachments, chat_files=files)
    who = chat.requester_for(base.principal)
    fields: dict[str, object] = {"display_name": MaskedText("leave-rules.pdf"), **(upload or {})}
    made = dataclasses.replace(
        UploadedFile(uuid4(), "b" * 64, 1000, "application/pdf", MaskedText("x"), False),
        **fields,
    )
    files.add_upload(who, made)
    return chat, files, made.object_id


async def _call(chat: ChatServices, method: str, path: str, body: object = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        content = None if body is None else json.dumps(body)
        return await client.request(method, path, content=content)


async def test_with_the_lens_flow_a_file_is_attached_and_waits_to_be_read() -> None:
    chat, _, file_id = await _world()
    chat_id = uuid4()
    response = await _call(
        chat, "POST", f"/api/v1/chats/{chat_id}/attachments", {"fileId": str(file_id)}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["name"], body["kind"], body["status"]) == ("leave-rules.pdf", "pdf", "pending")
    listed = await _call(chat, "GET", f"/api/v1/chats/{chat_id}/attachments")
    assert listed.json()["flow"] == "lens"
    assert [i["id"] for i in listed.json()["items"]] == [body["id"]]
    gone = await _call(chat, "DELETE", f"/api/v1/chats/{chat_id}/attachments/{body['id']}")
    assert gone.status_code == 204
    assert (await _call(chat, "GET", f"/api/v1/chats/{chat_id}/attachments")).json()["items"] == []


async def test_with_the_normal_flow_files_are_kept_but_not_read() -> None:
    chat, _, file_id = await _world("normal")
    response = await _call(
        chat, "POST", f"/api/v1/chats/{uuid4()}/attachments", {"fileId": str(file_id)}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "file_reading_off"


async def test_only_the_uploader_can_attach_and_only_a_clean_readable_file() -> None:
    chat, _, _ = await _world()
    missing = await _call(
        chat, "POST", f"/api/v1/chats/{uuid4()}/attachments", {"fileId": str(uuid4())}
    )
    assert missing.status_code == 404, "someone else's upload looks the same as none"
    for knobs, status in (
        ({"blocked": True}, 422),
        ({"mime": "image/png"}, 415),
        ({"mime": "application/json"}, 415),  # Lens's Chat lane refuses JSON (review of #575)
        ({"size_bytes": 21 * 1024 * 1024}, 413),
    ):
        chat, _, file_id = await _world(upload=knobs)
        response = await _call(
            chat, "POST", f"/api/v1/chats/{uuid4()}/attachments", {"fileId": str(file_id)}
        )
        assert response.status_code == status, knobs
    bad = await _call(chat, "POST", f"/api/v1/chats/{uuid4()}/attachments", {"name": "x"})
    assert bad.status_code == 400, "no field a client could lie about"


async def _ready(
    chat: ChatServices,
    files: FakeChatFileStore,
    file_id: UUID,
    texts: Sequence[str] = ("night shift allowance is 300 rupees",),
) -> UUID:
    assert chat.principal is not None
    assert chat.attachments is not None
    chat_id = uuid4()
    await _call(chat, "POST", f"/api/v1/chats/{chat_id}/attachments", {"fileId": str(file_id)})
    claimed = await files.claim_next("lens-1")
    assert claimed is not None
    chunks = [ChatFileChunk(n, text, ("Pay",), 2, VEC) for n, text in enumerate(texts)]
    await files.store_chunks("lens-1", claimed.attachment_id, chunks)
    await chat.attachments.mark_ready("lens-1", claimed.attachment_id, chunk_count=len(chunks))
    return chat_id


async def test_an_answer_searches_the_chats_own_files_labelled_as_the_users() -> None:
    chat, files, file_id = await _world()
    chat_id = await _ready(chat, files, file_id)
    assert chat.principal is not None
    ports = chat.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id)
    evidence = await ports.retriever.retrieve(
        query="night shift allowance",
        lane=Lane.DRAFT,
        user_hash=b"h",
        groups=frozenset(),  # no collections at all: the user's own file still answers
        collections=frozenset(),
    )
    titles = [e.title for e in evidence]
    assert UPLOAD_TITLE + "leave-rules.pdf" in titles, "labelled as the user's own (#466)"
    mine = next(e for e in evidence if e.title.startswith(UPLOAD_TITLE))
    assert mine.source == "user_file", "Weave keeps it out of policy answers and marks it"
    assert mine.page == 2
    assert "300 rupees" in mine.text
    stranger = Principal("someone-else", ORG, frozenset({"billing"}))
    theirs = chat.ports_for(stranger, request_id=uuid4(), chat_id=chat_id)
    evidence = await theirs.retriever.retrieve(
        query="night shift allowance",
        lane=Lane.DRAFT,
        user_hash=b"h",
        groups=frozenset({"billing"}),
        collections=frozenset(),
    )
    assert not any(e.title.startswith(UPLOAD_TITLE) for e in evidence), "I-5"


async def test_a_policy_answer_never_quotes_an_uploaded_file() -> None:
    """I-4: a doctored "tariff order" a user attached must not be cited as the utility's rule."""
    chat, files, file_id = await _world()
    chat_id = await _ready(chat, files, file_id)
    assert chat.principal is not None
    ports = chat.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id)
    assert Lane.POLICY not in UPLOAD_LANES
    for lane in set(Lane) - UPLOAD_LANES:
        for groups in (frozenset[str](), frozenset({"billing"})):
            evidence = await ports.retriever.retrieve(
                query="night shift allowance",
                lane=lane,
                user_hash=b"h",
                groups=groups,
                collections=frozenset(),
            )
            assert not any(e.title.startswith(UPLOAD_TITLE) for e in evidence), lane
            assert not any(e.source == "user_file" for e in evidence), lane


async def test_a_general_question_searches_only_the_users_files() -> None:
    """The general lane (out_of_scope) is tried against the chat's files before general chat
    (ADR 0035); it never reads the utility's documents, which reach it through the policy
    guard instead."""
    chat, files, file_id = await _world()
    chat_id = await _ready(chat, files, file_id)
    assert chat.principal is not None
    ports = chat.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id)
    assert ports.user_files, "Weave is told it may try the user's files"
    evidence = await ports.retriever.retrieve(
        query="night shift allowance",
        lane=Lane.OUT_OF_SCOPE,
        user_hash=b"h",
        groups=frozenset({"billing"}),
        collections=frozenset(),
    )
    assert evidence, "the user's file is found"
    assert all(e.source == "user_file" for e in evidence)
    assert all(e.title.startswith(UPLOAD_TITLE) for e in evidence)
    normal = dataclasses.replace(chat, file_flow="normal")
    assert not normal.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id).user_files


async def test_a_reopened_answer_still_shows_the_quote_as_the_users_file() -> None:
    """A stored citation of a chat file reads as the user's own upload, not "Source" or a
    knowledge article, when the chat is opened again (ADR 0035, I-4)."""
    chat, _, file_id = await _world()
    conversations = FakeConversations()
    chat = dataclasses.replace(chat, chats=conversations, messages=conversations)
    assert chat.principal is not None
    assert chat.attachments is not None
    who = chat.requester_for(chat.principal)
    chat_id = await conversations.create(who)
    await _call(chat, "POST", f"/api/v1/chats/{chat_id}/attachments", {"fileId": str(file_id)})
    [attachment] = await chat.attachments.list_for_chat(who, chat_id)
    await conversations.add_user_message(who, chat_id, MaskedText("What does my file say?"))
    cite = NewCitation(uuid4(), attachment.id, "night shift allowance is 300 rupees")
    reply = AssistantReply(
        "answered", MaskedText("Your file says 300 rupees [1]."), citations=(cite,)
    )
    await conversations.add_reply(who, chat_id, reply)

    body = (await _call(chat, "GET", f"/api/v1/chats/{chat_id}")).json()

    [source] = body["sources"].values()
    assert source["title"] == UPLOAD_TITLE + "leave-rules.pdf"
    assert source["kind"] == "pdf-attached"


async def test_removing_a_file_drops_what_was_read_from_it() -> None:
    chat, files, file_id = await _world()
    chat_id = await _ready(chat, files, file_id)
    [attachment] = files.chunks
    path = f"/api/v1/chats/{chat_id}/attachments/{attachment}"
    assert (await _call(chat, "DELETE", path)).status_code == 204
    assert files.chunks == {}


async def test_with_the_normal_flow_answers_never_search_chat_files() -> None:
    chat, files, file_id = await _world()
    chat_id = await _ready(chat, files, file_id)
    assert chat.principal is not None
    normal = dataclasses.replace(chat, file_flow="normal")
    retriever = normal.ports_for(
        normal.principal or chat.principal, request_id=uuid4(), chat_id=chat_id
    ).retriever
    assert isinstance(retriever, VaultRetriever)
    assert retriever.chat_files is None


async def test_a_small_file_is_given_whole_in_order_whatever_the_question() -> None:
    """ "Explain this" matches no passage; a small file still reaches the model, all of it, as
    the user's own, unranked so no threshold can drop it (ADR 0035 amendment)."""
    chat, files, file_id = await _world()
    texts = ["Invoice 42", "Energy charge 1,200 rupees", "Total due 1,450 rupees"]
    chat_id = await _ready(chat, files, file_id, texts)
    assert chat.principal is not None
    user_files = chat.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id).user_files
    assert isinstance(user_files, VaultUserFiles)

    evidence = await user_files.evidence(query="explain this")

    assert [e.text for e in evidence] == texts
    assert all(e.source == "user_file" and e.score is None for e in evidence)
    assert all(e.title == UPLOAD_TITLE + "leave-rules.pdf" for e in evidence)
    stranger = Principal("someone-else", ORG, frozenset({"billing"}))
    theirs = chat.ports_for(stranger, request_id=uuid4(), chat_id=chat_id).user_files
    assert theirs is not None
    assert await theirs.evidence(query="explain this") == [], "I-5"


async def test_a_larger_file_gives_its_best_matches_with_no_threshold() -> None:
    chat, files, file_id = await _world()
    texts = [f"clause {n} of the agreement" for n in range(CHAT_FILE_WHOLE_K + 1)]
    chat_id = await _ready(chat, files, file_id, texts)
    assert chat.principal is not None
    user_files = chat.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id).user_files
    assert user_files is not None

    evidence = await user_files.evidence(query="explain this")

    assert 1 <= len(evidence) <= EVIDENCE_N
    assert all(e.source == "user_file" and e.score is not None for e in evidence)
    assert {e.text for e in evidence} <= set(texts)


async def test_a_chat_with_no_ready_file_gives_no_file_evidence() -> None:
    chat, _, file_id = await _world()
    chat_id = uuid4()
    await _call(chat, "POST", f"/api/v1/chats/{chat_id}/attachments", {"fileId": str(file_id)})
    assert chat.principal is not None
    user_files = chat.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id).user_files
    assert user_files is not None
    assert await user_files.evidence(query="summarise this") == [], "still pending"


async def test_every_search_stage_and_the_answer_are_timed() -> None:
    def count(name: str, labels: dict[str, str]) -> float:
        return METRICS.registry.get_sample_value(name, labels) or 0

    chat, files, file_id = await _world()
    chat_id = await _ready(chat, files, file_id)
    assert chat.principal is not None
    stages = ("embed", "chat_files", "rerank", "total")
    before = {s: count("utinix_search_seconds_count", {"stage": s}) for s in stages}
    ports = chat.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id)
    await ports.retriever.retrieve(
        query="night shift allowance",
        lane=Lane.DRAFT,
        user_hash=b"h",
        groups=frozenset(),
        collections=frozenset(),
    )
    for stage in stages:
        assert count("utinix_search_seconds_count", {"stage": stage}) == before[stage] + 1, stage

    emitter = EventEmitter(message_id=uuid4(), clock=SystemClock())

    async def answer() -> AsyncIterator[WeaveEvent]:
        yield emitter.started(model_alias="reason", assistant_id=None)
        yield emitter.text_delta("300 rupees")
        yield emitter.message_completed(outcome="answered", refusal_type=None, usage=None)

    first = count("utinix_answer_first_text_seconds_count", {})
    answered = count("utinix_answers_total", {"outcome": "answered"})
    events: list[WeaveEvent] = [e async for e in timed_answer(answer(), 0.0)]
    assert len(events) == 3
    assert count("utinix_answer_first_text_seconds_count", {}) == first + 1
    assert count("utinix_answers_total", {"outcome": "answered"}) == answered + 1


def test_the_routes_are_in_the_contract() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    path = spec["paths"]["/api/v1/chats/{chat_id}/attachments"]
    assert path["post"]["operationId"] == "attachChatFile"
    assert path["get"]["operationId"] == "listChatFiles"
    one = spec["paths"]["/api/v1/chats/{chat_id}/attachments/{attachment_id}"]
    assert one["delete"]["operationId"] == "removeChatFile"
