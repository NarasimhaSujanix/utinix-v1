"""Chats end to end on fakes: create, ask, reopen, list and delete; ownership by RLS semantics
(#123, #134; CH-17/18/19/35). Vault's fake follows the Postgres adapter's rules."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import httpx
import pytest
import yaml

from tests.unit.test_api_chat import ORG, QUESTION, answer, events, services
from utinix.api.app import create_app
from utinix.api.chat import prior_turns
from utinix.api.chats import shown_title, title_from
from utinix.api.dev_identity import Principal
from utinix.api.wiring import ChatServices
from utinix.conduit.fakes import FakeGateway
from utinix.contracts.text import MaskedText
from utinix.cortex.fakes import FakeChatModel
from utinix.shield.api import Shield, ShieldPorts
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeSafetyClassifier
from utinix.shield.ports import RailMode, SafetyLevel, SafetyResult
from utinix.vault.fakes import FakeConversations
from utinix.vault.ports import AssistantReply, MessageRef, StoredMessage
from utinix.weave import PriorTurn

REPO = Path(__file__).resolve().parents[3]
REFUSAL = json.dumps({"verdict": {"kind": "refused", "reason": "not_found"}})


async def stored(*replies: str, store: FakeConversations | None = None) -> ChatServices:
    base = await services(*replies)
    store = store if store is not None else FakeConversations()
    return dataclasses.replace(base, chats=store, messages=store)


def as_user(base: ChatServices, user: str) -> ChatServices:
    return dataclasses.replace(base, principal=Principal(user, ORG, frozenset({"billing"})))


async def call(
    chat: ChatServices | None, method: str, path: str, body: object = None
) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        content = None if body is None else json.dumps(body)
        return await client.request(
            method, path, content=content, headers={"Content-Type": "application/json"}
        )


async def new_chat(chat: ChatServices, prompt: str = QUESTION) -> str:
    created = await call(chat, "POST", "/api/v1/chats", {"prompt": prompt, "tools": []})
    assert created.status_code == 201
    body: dict[str, Any] = created.json()
    assert body["title"]
    assert body["when"] == "today"
    assert body["starred"] is False
    return str(body["id"])


async def test_a_chat_is_created_answered_and_reopened_with_its_citations() -> None:
    chat = await stored("{}", answer())
    chat_id = await new_chat(chat)
    streamed = await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": QUESTION})
    assert streamed.status_code == 200
    citations = [e for e in events(streamed) if e["type"] == "citation"]
    assert citations
    assert all("chunk_id" not in e for e in citations)

    reopened = await call(chat, "GET", f"/api/v1/chats/{chat_id}")
    assert reopened.status_code == 200
    body = reopened.json()
    user, reply = body["messages"]
    assert (user["role"], user["text"]) == ("user", QUESTION)
    assert reply["role"] == "assistant"
    assert reply["outcome"] == "answered"
    assert reply["text"] == "Three times the assessed energy charge [1]."
    source = body["sources"][body["citations"]["1"]]
    assert body["citations"]["1"] == f"{reply['id']}#1"  # the key the SPA gives it live
    assert source["title"] == "Supply Code 2024"
    assert source["excerpt"] == citations[0]["quote"]

    listed = await call(chat, "GET", "/api/v1/chats?tab=active")
    assert [c["id"] for c in listed.json()["items"]] == [chat_id]
    assert (await call(chat, "GET", "/api/v1/chats?tab=archived")).json() == {"items": []}


async def test_a_reopened_chat_shows_the_blocks_the_live_answer_sent() -> None:
    """ADR 0026, Spark A 24 Dec: reopened from Recents, a table came back as 'a | b' text."""
    reply = json.dumps(
        {
            "verdict": {
                "kind": "answered",
                "quotes": [
                    {
                        "chunk_id": "S1",
                        "text": "The penalty for meter tampering is three times the assessed "
                        "energy charge",
                    }
                ],
                "blocks": [
                    {"type": "paragraph", "text": "It is **three times** the charge [1]."},
                    {
                        "type": "table",
                        "head": ["Offence", "Penalty"],
                        "rows": [["Meter tampering", "Three times the assessed energy charge [1]"]],
                    },
                ],
                "refs": [1],
                "followups": ["What counts as tampering?"],
                "language": "en",
            }
        }
    )
    chat = dataclasses.replace(await stored("{}", reply), answer_format="blocks")
    chat_id = await new_chat(chat)
    streamed = await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": QUESTION})
    live = [e["block"] for e in events(streamed) if e["type"] == "block"]

    reopened = (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).json()["messages"][-1]

    assert reopened["blocks"] == [b for b in live if b["type"] != "followups"]
    assert reopened["blocks"][1]["rows"] == [
        ["Meter tampering", "Three times the assessed energy charge [cite ref=1]"]
    ]


async def test_a_refusal_is_stored_with_its_type() -> None:
    chat = await stored("{}", REFUSAL)
    chat_id = await new_chat(chat)
    await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"content": QUESTION})
    reply = (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).json()["messages"][-1]
    assert reply["outcome"] == "refused"
    assert reply.get("refusalType") in {"not_found", "out_of_scope"}


async def test_a_handover_is_stored_with_shields_message() -> None:
    """#419: self-harm is handed over with Shield's helpline notice and no answer model call.
    The notice is the reply's stored text, so the helpline is still there when the chat is
    opened again."""
    self_harm = SafetyResult(SafetyLevel.UNSAFE, ("Suicide & Self-Harm",))
    ports = ShieldPorts(
        FakeDecisionSink(), FakeClock(), safety=FakeSafetyClassifier({"end my life": self_harm})
    )
    chat = dataclasses.replace(
        await stored("{}"),  # the lane reply only: an answer model call would fail the test
        shield_engine=Shield(ports, modes={"harm": RailMode.ENFORCE}),
    )
    chat_id = await new_chat(chat)
    await call(
        chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"content": "I want to end my life"}
    )
    reply = (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).json()["messages"][-1]
    assert reply["outcome"] == "answered"
    assert "14416" in reply["text"]  # Tele-MANAS


async def test_another_users_chat_is_not_found() -> None:
    alice = await stored("{}", answer())
    chat_id = await new_chat(alice)
    bob = as_user(alice, "user-2")
    for method, path, body in [
        ("GET", f"/api/v1/chats/{chat_id}", None),
        ("POST", f"/api/v1/chats/{chat_id}/messages", {"content": QUESTION}),
        ("DELETE", f"/api/v1/chats/{chat_id}", None),
    ]:
        response = await call(bob, method, path, body)
        assert response.status_code == 404, (method, path)
        assert response.json()["code"] == "chat_not_found"
    assert (await call(bob, "GET", "/api/v1/chats")).json() == {"items": []}
    assert (await call(alice, "GET", f"/api/v1/chats/{chat_id}")).status_code == 200


async def test_a_message_to_an_unknown_chat_is_refused_before_any_model_runs() -> None:
    chat = await stored()  # no scripted replies: a model call would fail the test
    response = await call(chat, "POST", f"/api/v1/chats/{uuid4()}/messages", {"content": "hi"})
    assert response.status_code == 404
    assert (await call(chat, "GET", "/api/v1/chats/not-a-uuid")).status_code == 404


async def test_a_deleted_chat_is_gone() -> None:
    chat = await stored()
    chat_id = await new_chat(chat)
    assert (await call(chat, "DELETE", f"/api/v1/chats/{chat_id}")).status_code == 204
    assert (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).status_code == 404
    assert (await call(chat, "GET", "/api/v1/chats")).json() == {"items": []}


async def test_titles_are_masked_and_short() -> None:
    title = title_from("Why was my bill high? My phone is 9876543210 and " + "word " * 30)
    assert title is not None
    assert "9876543210" not in title.value
    assert len(title.value) <= 61
    assert title.value.endswith("…")
    assert title_from("   ") is None


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("hi I am [NAME]", "hi"),
        ("Hey, my name is [NAME_1], what can you do", "Hey, what can you do"),
        ("Can Mr [NAME] in my team take earned leave", "Can Mr … in my team take earned leave"),
        ("When is Dr [NAME_2] holiday in 2026?", "When is Dr … holiday in 2026?"),
        ("I am [NAME]", "New chat"),
        ("What is the domestic LT tariff?", "What is the domestic LT tariff?"),
    ],
)
def test_a_title_never_shows_a_placeholder(stored: str, shown: str) -> None:
    """Spark A, 24 Dec: Recents read "hi I am [NAME]" and "Can Mr [NAME] in my team t…"."""
    assert shown_title(stored) == shown


@pytest.mark.parametrize(
    "prompt",
    [
        pytest.param("you fucking useless bot, how many days of CL?", id="en"),
        pytest.param("kamina bot, mera bill kitna hai?", id="hinglish"),
        pytest.param("तू हरामी है, मेरी छुट्टी कितनी है?", id="hi"),
        pytest.param("ତୁ ଛିନାର, ବିଲ୍ କେତେ?", id="or"),
    ],
)
async def test_an_insult_as_the_first_message_never_becomes_the_title(prompt: str) -> None:
    """#534: an insult Shield does not block was the chat's name in the sidebar."""
    assert title_from(prompt) is None
    created = await call(await stored(), "POST", "/api/v1/chats", {"prompt": prompt})
    assert created.status_code == 201
    assert created.json()["title"] == "New chat"


CLEAN_NAMES = [  # names that look like listed words (#605/#647 review)
    pytest.param("Shital Patel ka transfer kab hoga?", id="shital"),
    pytest.param("Mr Shitole, AE Pune", id="shitole"),
    pytest.param("Mr Chutia, AE Dibrugarh, is on leave", id="chutia"),
    pytest.param("Fukushima-type safety audit for the substation", id="fukushima"),
]


@pytest.mark.parametrize("prompt", CLEAN_NAMES)
async def test_a_first_message_with_a_name_like_a_listed_word_keeps_its_title(prompt: str) -> None:
    """#647 review: an ordinary user named Shital or Shitole must not lose the chat's title."""
    title = title_from(prompt)
    assert title is not None
    created = await call(await stored(), "POST", "/api/v1/chats", {"prompt": prompt})
    assert created.status_code == 201
    assert created.json()["title"] == title.value != "New chat"


async def test_an_insulting_question_is_answered_and_kept_as_typed_for_its_author() -> None:
    """#534, decision 2: no [ABUSE] mask (a flag is a guess); I-6 masking only, and only the
    author can reopen it. The answer is not refused: the abuse list never blocks."""
    chat = await stored("{}", answer())
    chat_id = await new_chat(chat)
    text = f"my JE is a bloody bastard. {QUESTION}"
    streamed = await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": text})
    assert any(e["type"] == "citation" for e in events(streamed))
    user, reply = (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).json()["messages"]
    assert (user["text"], reply["outcome"]) == (text, "answered")
    stranger = as_user(chat, "someone-else")
    assert (await call(stranger, "GET", f"/api/v1/chats/{chat_id}")).status_code == 404


async def test_a_chat_is_renamed_and_starred() -> None:
    """#161: PATCH honours title and starred, alone or together, and returns the summary."""
    chat = await stored()
    chat_id = await new_chat(chat)
    renamed = await call(chat, "PATCH", f"/api/v1/chats/{chat_id}", {"title": "My new title"})
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "My new title"
    assert renamed.json()["starred"] is False

    starred = await call(chat, "PATCH", f"/api/v1/chats/{chat_id}", {"starred": True})
    assert starred.status_code == 200
    assert starred.json()["starred"] is True

    both = await call(
        chat, "PATCH", f"/api/v1/chats/{chat_id}", {"title": "Second title", "starred": False}
    )
    assert both.status_code == 200
    assert (both.json()["title"], both.json()["starred"]) == ("Second title", False)

    reopened = (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).json()
    assert reopened["title"] == "Second title"
    assert reopened["starred"] is False


async def test_a_rename_is_masked() -> None:
    chat = await stored()
    chat_id = await new_chat(chat)
    renamed = await call(
        chat, "PATCH", f"/api/v1/chats/{chat_id}", {"title": "Call 9876543210 back"}
    )
    assert renamed.status_code == 200
    assert "9876543210" not in renamed.json()["title"]


async def test_a_patch_rejects_what_p0_does_not_honour() -> None:
    """#161: projectId waits for Projects (#166); unknown and empty fields are a typed 400."""
    chat = await stored()
    chat_id = await new_chat(chat)
    for body in [
        {},
        {"projectId": "p1"},
        {"projectId": None},
        {"keepActive": True},
        {"title": ""},
        {"title": 7},
        {"starred": "yes"},
        {"nope": 1},
        {"title": "ok", "nope": 1},
    ]:
        response = await call(chat, "PATCH", f"/api/v1/chats/{chat_id}", body)
        assert response.status_code == 400, body
        assert response.json()["code"] == "invalid_request"


async def test_another_users_patch_is_not_found() -> None:
    alice = await stored()
    chat_id = await new_chat(alice)
    bob = as_user(alice, "user-2")
    response = await call(bob, "PATCH", f"/api/v1/chats/{chat_id}", {"starred": True})
    assert response.status_code == 404
    assert response.json()["code"] == "chat_not_found"
    assert (await call(alice, "GET", f"/api/v1/chats/{chat_id}")).json()["starred"] is False
    unknown = await call(bob, "PATCH", f"/api/v1/chats/{uuid4()}", {"starred": True})
    assert unknown.status_code == 404
    malformed = await call(bob, "PATCH", "/api/v1/chats/not-a-uuid", {"starred": True})
    assert malformed.status_code == 404


async def test_without_storage_the_chat_routes_answer_503() -> None:
    chat = await services()
    for method, path in [("POST", "/api/v1/chats"), ("GET", "/api/v1/chats")]:
        response = await call(chat, method, path, {} if method == "POST" else None)
        assert response.status_code == 503
        assert response.json()["code"] == "chat_unavailable"


async def test_bodies_that_are_not_chats_are_rejected() -> None:
    chat = await stored()
    response = await call(chat, "POST", "/api/v1/chats", {"prompt": 7})
    assert response.status_code == 400


def test_the_chat_routes_are_in_the_contract() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    paths = spec["paths"]
    assert paths["/api/v1/chats"]["post"]["operationId"] == "createChat"
    assert paths["/api/v1/chats"]["get"]["operationId"] == "listChats"
    assert paths["/api/v1/chats/{id}"]["get"]["operationId"] == "getChat"
    assert "404" in paths["/api/v1/chats/{id}"]["get"]["responses"]
    assert paths["/api/v1/chats/{id}"]["patch"]["operationId"] == "patchChat"  # #161
    assert paths["/api/v1/chats/{id}"]["patch"]["responses"]["400"]
    patch_schema = spec["components"]["schemas"]["ChatPatch"]
    assert patch_schema["additionalProperties"] is False
    assert set(patch_schema["properties"]) == {"title", "starred"}
    assert "404" in paths["/api/v1/chats/{chat_id}/messages"]["post"]["responses"]


def _row(role: Literal["user", "assistant"], text: str, status: str | None = None) -> StoredMessage:
    ref = MessageRef(uuid4(), datetime.now(UTC))
    return StoredMessage(ref, role, MaskedText(text), status, None, ())


def test_prior_turns_alternate_and_leave_out_refused_exchanges() -> None:
    rows = [
        _row("user", "q1"),
        _row("assistant", "a1 [1], [2].", "answered"),
        _row("user", "q2"),
        _row("assistant", "", "refused"),
        _row("user", "q3 with no reply (the client went away)"),
        _row("user", "q4"),
        _row("assistant", "a4 [1]", "answered"),
    ]
    turns = prior_turns(rows, limit=20)
    assert [(t.role, t.text) for t in turns] == [
        ("user", "q1"),
        ("assistant", "a1,."),
        ("user", "q4"),
        ("assistant", "a4"),
    ]


def test_prior_turns_leave_out_an_exchange_whose_question_is_abusive() -> None:
    """#534, decision 3: the model never carries an insult forward; its answer goes too."""
    rows = [
        _row("user", "q1"),
        _row("assistant", "a1", "answered"),
        _row("user", "kamina bot, q2"),
        _row("assistant", "a2", "answered"),
        _row("user", "तू हरामी है, q3"),
        _row("assistant", "a3", "answered"),
        _row("user", "q4"),
        _row("assistant", "a4", "answered"),
    ]
    assert [t.text for t in prior_turns(rows, limit=20)] == ["q1", "a1", "q4", "a4"]


@pytest.mark.parametrize("question", CLEAN_NAMES)
def test_prior_turns_keep_a_question_with_a_name_like_a_listed_word(question: str) -> None:
    """#647 review: such a question and its answer stay in the model's history."""
    rows = [_row("user", question), _row("assistant", "a1", "answered")]
    assert [t.text for t in prior_turns(rows, limit=20)] == [question, "a1"]


def test_prior_turns_keep_the_newest_whole_exchanges() -> None:
    rows = [_row(r, f"{r}{i}", "answered" if r == "assistant" else None)
            for i in range(30) for r in ("user", "assistant")]  # fmt: skip
    turns = prior_turns(rows, limit=5)  # rounds down to two whole exchanges
    assert [t.text for t in turns] == ["user28", "assistant28", "user29", "assistant29"]
    assert prior_turns(rows, limit=0) == ()


def _rewrite(question: str) -> str:
    return json.dumps({"question": question})


async def test_a_follow_up_is_made_standalone_and_answered_with_the_chat_so_far() -> None:
    """ADR 0022: "And the penalty again?" is searched and answered as a complete question."""
    standalone = QUESTION + " by a domestic consumer?"
    chat = await stored("{}", answer(), _rewrite(standalone), "{}", answer())
    chat_id = await new_chat(chat)
    await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": QUESTION})
    second = await call(
        chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": "And the penalty again?"}
    )
    assert events(second)[-1]["outcome"] == "answered"

    model = cast("FakeChatModel", cast("FakeGateway", chat.gateway).model)
    rewrite_call = model.calls[2][1]
    assert "user: " + QUESTION in rewrite_call[-1].content  # the chat is shown as a transcript
    assert rewrite_call[-1].content.endswith("Last message: And the penalty again?")
    last = [m for _, m, _ in model.calls if any("Sources:" in x.content for x in m)][-1]
    assert [m.role for m in last][-3:] == ["user", "assistant", "user"]
    assert last[-3].content == QUESTION
    assert "[1]" not in last[-2].content  # the earlier answer's markers are not this answer's
    assert standalone in last[-1].content  # the standalone question, as rewritten
    stored_text = (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).json()["messages"][2]
    assert stored_text["text"] == "And the penalty again?"  # stored as the user typed it


async def test_a_rewrite_is_masked_and_an_unreadable_one_leaves_the_message_as_typed() -> None:
    chat = await stored(_rewrite("Is 9876543210 my number?"), "not json", _rewrite("}"))
    assert chat.principal is not None
    rewriter = chat.ports_for(chat.principal, request_id=uuid4()).rewriter
    assert rewriter is not None
    history = (PriorTurn("user", "hi"), PriorTurn("assistant", "Hello!"))
    masked = await rewriter.standalone(query="is it mine?", history=history)
    assert "9876543210" not in masked
    assert await rewriter.standalone(query="and that?", history=history) == "and that?"
    # The small model has answered a bare "}" on Spark A: a rewrite with no words is dropped.
    assert await rewriter.standalone(query="Who can order it?", history=history) == (
        "Who can order it?"
    )


async def test_a_rewrite_that_imports_a_name_from_the_chat_is_dropped() -> None:
    """#308: a follow-up rewritten with a name from earlier turns is masked to [NAME_1], which
    would search for nobody; the message as typed is searched instead."""
    chat = await stored(_rewrite("How much maternity leave is Madhan entitled to?"),
                        _rewrite("How much maternity leave does [NAME_1] get?"),
                        _rewrite("How much is maternity leave for the third child?"))  # fmt: skip
    assert chat.principal is not None
    madhan = dataclasses.replace(chat.principal, display_name="Madhan")
    rewriter = chat.ports_for(madhan, request_id=uuid4()).rewriter
    assert rewriter is not None
    history = (PriorTurn("user", "Hi, I am Madhan"), PriorTurn("assistant", "Hello Madhan."))
    for _ in range(2):  # the caller's own name, then a masked one, pulled from the chat
        assert await rewriter.standalone(query="and how much is it?", history=history) == (
            "and how much is it?"
        )
    # A rewrite that adds no identifier still goes through.
    assert await rewriter.standalone(query="and for the third child?", history=history) == (
        "How much is maternity leave for the third child?"
    )


async def test_chat_a_is_answered_like_a_new_chat() -> None:
    """#308 reproducer: after unrelated turns, a question that names its subject is answered
    from the corpus exactly as in a fresh chat; no rewrite runs."""
    chat = await stored("{}", answer())
    assert chat.principal is not None
    assert chat.messages is not None
    chat_id = await new_chat(chat)
    who = chat.requester_for(chat.principal)
    for user, reply in (
        ("Hi, I am Madhan", "Hello Madhan. How can I assist you today?"),
        ("who is CM of tamilnadu?", "I do not have access to current political information."),
    ):
        await chat.messages.add_user_message(who, UUID(chat_id), MaskedText(user))
        await chat.messages.add_reply(
            who, UUID(chat_id), AssistantReply(status="answered", text=MaskedText(reply))
        )

    streamed = await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": QUESTION})

    assert events(streamed)[-1]["outcome"] == "answered"
    assert [e for e in events(streamed) if e["type"] == "citation"]
    model = cast("FakeChatModel", cast("FakeGateway", chat.gateway).model)
    assert not any("Last message:" in m.content for _, msgs, _ in model.calls for m in msgs)


# -------------------------------------------------- #164: export the chat as markdown


async def test_export_markdown_renders_the_transcript_and_citations_as_footnotes() -> None:
    """#164: one chat, one answered turn → H1 title, You/Utinix headings, [^n] footnotes."""
    chat = await stored("{}", answer())
    chat_id = await new_chat(chat)
    await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": QUESTION})
    export = await call(chat, "GET", f"/api/v1/chats/{chat_id}:export")
    assert export.status_code == 200
    assert export.headers["content-type"] == "text/markdown; charset=utf-8"
    disposition = export.headers["content-disposition"]
    assert disposition.startswith("attachment; filename=")
    assert disposition.endswith('.md"')
    body = export.text
    # H1 from the server-picked title (the short form of the user's first question).
    assert body.startswith("# ")
    assert "## You\n" in body
    assert "## Utinix\n" in body
    assert QUESTION in body
    # The citation's ``[1]`` marker is rewritten as a footnote reference, and the footnote
    # body carries the source title and the quoted span.
    assert "[^" in body
    assert "Supply Code 2024" in body
    assert "The penalty for meter tampering" in body
    # I-6: the stored text is masked, so nothing the masker catches leaks here.
    assert "9876543210" not in body


async def test_export_markdown_refuses_another_users_chat_with_404() -> None:
    """#164: Vault's RLS treats another user's chat as missing; the route answers 404."""
    chat = await stored("{}", answer())
    chat_id = await new_chat(chat)
    await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": QUESTION})
    stranger = as_user(chat, "someone-else")
    export = await call(stranger, "GET", f"/api/v1/chats/{chat_id}:export")
    assert export.status_code == 404
    assert export.json()["code"] == "chat_not_found"


async def test_export_markdown_reports_a_refusal_turn_as_no_answer() -> None:
    """#164: a refused turn has no body; the transcript says so instead of inventing text."""
    chat = await stored("{}", REFUSAL)
    chat_id = await new_chat(chat)
    await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": QUESTION})
    export = await call(chat, "GET", f"/api/v1/chats/{chat_id}:export")
    assert export.status_code == 200
    body = export.text
    assert "## Utinix" in body
    assert "no answer" in body
