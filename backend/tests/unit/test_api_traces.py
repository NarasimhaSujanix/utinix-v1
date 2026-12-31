"""Monitoring & audit > Traces on fakes: one answer's steps from the audit trail, Conduit's
request log and Shield's decisions, with no content. Postgres: test_audit_reader.py.
"""

from __future__ import annotations

import base64
import dataclasses
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import jsonschema
import pytest

from tests.unit.test_api_audit_log import (
    LOST,
    NOW,
    ORG,
    PRIYA,
    World,
    call,
    record,
    schema,
    world,
)
from utinix.api.dev_identity import Principal
from utinix.vault import api as vault
from utinix.vault.fakes import FakeTraceStore
from utinix.vault.ports import ModelCallRow, ShieldDecisionRow

FIND = "/admin/v1/monitoring/traces/actions/find"
MESSAGE = UUID(int=7)  # the chat message: audit object_id, and Shield's request_id
REQUEST = UUID(int=8)  # the HTTP request that asked it: audit request_id
T0 = NOW - timedelta(minutes=5)


def conduit_hex(w: World, user_id: str) -> str:
    """What Conduit writes for the same person: the same HMAC, as hex."""
    actor = w.chat.actor_hmac_for(user_id)
    return base64.urlsafe_b64decode(actor + "=" * (-len(actor) % 4)).hex()


def call_row(at_ms: int, latency: int, outcome: str = "ok") -> ModelCallRow:
    return ModelCallRow(
        started_at=T0 + timedelta(milliseconds=at_ms), alias="general", model="qwen3-32b",
        prompt_tokens=900, completion_tokens=212, latency_ms=latency, first_token_ms=180,
        outcome=outcome,
    )  # fmt: skip


async def answered(*roles: str, finished: str | None = "chat.answer.answered") -> World:
    w = await world(*roles)
    started = dataclasses.replace(
        record(w.chat, 1, action="chat.answer.started"),
        at=T0, request_id=REQUEST, object_id=str(MESSAGE),
    )  # fmt: skip
    w.reader.records = [started, record(w.chat, 2, action="relay.approve")]  # another request
    if finished:
        end = dataclasses.replace(
            record(w.chat, 3, action=finished,
                   details={"quote_count": 2, "output_tokens": 212, "refusal_type": "no_source"}),
            at=T0 + timedelta(milliseconds=2400), request_id=REQUEST, object_id=str(MESSAGE),
        )  # fmt: skip
        w.reader.records.append(end)
    store = FakeTraceStore()
    store.message_calls[(ORG, MESSAGE)] = [call_row(300, 1600)]
    store.decisions[(ORG, MESSAGE)] = [
        ShieldDecisionRow(T0 + timedelta(milliseconds=40), "ingress", "consumer_number", "mask",
                          "enforce"),
    ]  # fmt: skip
    w.chat = dataclasses.replace(w.chat, traces=store)
    return w


def old_rows(w: World) -> FakeTraceStore:
    """The request log as it was before calls carried a message id."""
    store = w.chat.traces
    assert isinstance(store, FakeTraceStore)
    store.message_calls.clear()
    store.calls[ORG] = [
        (conduit_hex(w, PRIYA), call_row(300, 1600)),
        (conduit_hex(w, str(uuid4())), call_row(400, 900)),  # someone else at the same time
        (conduit_hex(w, PRIYA), call_row(-60_000, 500)),  # the same person a minute earlier
    ]
    return store


async def find(w: World, body: object = None) -> dict[str, Any]:
    response = await call(w.chat, "POST", FIND, json=body or {"requestId": str(MESSAGE)})
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    jsonschema.validate(data, schema("Trace"))
    assert response.headers["cache-control"] == "no-store", "it names a colleague"
    return data


def labels(trace: dict[str, Any]) -> list[str]:
    return [str(s["label"]) for s in trace["spans"]]


def noted(trace: dict[str, Any], fragment: str) -> bool:
    return any(fragment in str(n) for n in trace["notes"])


async def test_an_answer_is_traced_from_audit_conduit_and_shield() -> None:
    trace = await find(await answered())
    assert trace["status"] == "answered"
    assert trace["durationMs"] == 2400
    assert trace["actor"] == "Priya Sen"
    assert labels(trace) == ["Weave", "Shield (ingress)", "Conduit · general", "Weave"]
    conduit, answer = trace["spans"][2], trace["spans"][3]
    assert conduit["duration"] == "1600 ms"
    assert conduit["start"] == 12.5  # 300 of 2400 ms
    assert "212 tokens" in answer["note"]


async def test_two_questions_within_a_second_show_only_their_own_calls() -> None:
    w = await answered()
    other = UUID(int=9)
    w.reader.records += [
        dataclasses.replace(r, seq=r.seq + 10, at=r.at + timedelta(milliseconds=500),
                            request_id=uuid4(), object_id=str(other))
        for r in w.reader.records if r.object_id == str(MESSAGE)
    ]  # fmt: skip
    store = w.chat.traces
    assert isinstance(store, FakeTraceStore)
    store.message_calls[(ORG, other)] = [call_row(700, 800), call_row(1500, 850)]
    first, second = await find(w), await find(w, {"requestId": str(other)})

    def calls(trace: dict[str, Any]) -> list[str]:
        return [s["duration"] for s in trace["spans"] if s["label"].startswith("Conduit")]

    assert calls(first) == ["1600 ms"]
    assert calls(second) == ["800 ms", "850 ms"]
    assert not noted(first, "same person")
    assert not noted(second, "same person")


async def test_an_exact_match_leaves_out_calls_with_no_message_id() -> None:
    w = await answered()
    store = old_rows(w)
    store.message_calls[(ORG, MESSAGE)] = [call_row(350, 1500)]
    trace = await find(w)
    assert [s["duration"] for s in trace["spans"] if s["label"].startswith("Conduit")] == [
        "1500 ms"
    ]
    assert not noted(trace, "same person")


async def test_old_calls_are_matched_by_the_asker_and_the_window() -> None:
    w = await answered()
    old_rows(w)
    trace = await find(w)
    assert labels(trace).count("Conduit · general") == 1
    assert noted(trace, "same person")


async def test_an_answer_with_no_model_calls_says_so() -> None:
    w = await answered()
    old_rows(w).calls.clear()
    trace = await find(w)
    assert "Conduit · general" not in labels(trace)
    assert noted(trace, "No model calls")
    assert not noted(trace, "same person")


async def test_a_trace_can_be_found_by_the_chat_message_id() -> None:
    w = await answered()
    w.reader.records = [
        dataclasses.replace(r, request_id=uuid4()) if r.request_id == REQUEST else r
        for r in w.reader.records
    ]
    trace = await find(w)
    assert trace["status"] == "answered", "found through object_id"
    assert "Shield (ingress)" in labels(trace)


async def test_shield_decisions_are_matched_by_the_chat_message_id() -> None:
    """Shield records the chat message id, not the HTTP request id (#545)."""
    trace = await find(await answered(), {"requestId": str(REQUEST)})
    assert labels(trace).count("Shield (ingress)") == 1
    assert not noted(trace, "No Shield decisions")


async def test_a_request_with_no_chat_message_has_no_shield_lookup() -> None:
    w = await answered()
    w.reader.records = [dataclasses.replace(r, object_id=None) for r in w.reader.records]
    trace = await find(w, {"requestId": str(REQUEST)})
    assert "Shield (ingress)" not in labels(trace)
    assert noted(trace, "No Shield decisions")


async def test_no_question_or_answer_text_is_returned() -> None:
    w = await answered()
    response = await call(w.chat, "POST", FIND, json={"requestId": str(MESSAGE)})
    body = response.json()
    assert set(body) <= {"requestId", "status", "startedAt", "time", "durationMs", "actor",
                         "spans", "notes"}  # fmt: skip
    assert w.chat.actor_hmac_for(PRIYA) not in response.text
    assert conduit_hex(w, PRIYA) not in response.text


@pytest.mark.parametrize(
    ("finished", "status"),
    [("chat.answer.refused", "refused"), (None, "in_progress")],
)
async def test_the_status_follows_the_last_event(finished: str | None, status: str) -> None:
    trace = await find(await answered(finished=finished))
    assert trace["status"] == status
    assert ("durationMs" in trace) is (finished is not None)


async def test_an_answer_with_no_outcome_after_ten_minutes_is_unfinished() -> None:
    w = await answered(finished=None)
    w.reader.records = [
        dataclasses.replace(r, at=r.at - timedelta(hours=1)) for r in w.reader.records
    ]
    trace = await find(w)
    assert trace["status"] == "unfinished"
    assert noted(trace, "may have failed")


async def test_a_security_admin_sees_shield_but_not_the_request_log() -> None:
    trace = await find(await answered("security_admin"))
    assert "Conduit · general" not in labels(trace)
    assert "Shield (ingress)" in labels(trace)
    assert noted(trace, "cannot see Conduit")
    assert not noted(trace, "same person")
    assert not noted(trace, "No model calls")


@pytest.mark.parametrize("role", ["platform_admin", "budget_owner", "knowledge_owner"])
async def test_roles_without_view_audit_log_are_refused(role: str) -> None:
    w = await answered(role)
    response = await call(w.chat, "POST", FIND, json={"requestId": str(MESSAGE)})
    assert response.status_code == 403


async def test_another_orgs_request_is_not_found() -> None:
    w = await answered()
    other = Principal(str(uuid4()), uuid4(), frozenset(), roles=frozenset({"auditor"}))
    chat = dataclasses.replace(w.chat, principal=other)
    response = await call(chat, "POST", FIND, json={"requestId": str(MESSAGE)})
    assert (response.status_code, response.json()["code"]) == (404, "trace_not_found")


@pytest.mark.parametrize(
    "body",
    [b"", b"not json", b"[]", b"{}", b'{"requestId": "req_8f21c0"}', b'{"requestId": 7}',
     b'{"requestId": "00000000-0000-0000-0000-000000000007", "user_id": "x"}'],
)  # fmt: skip
async def test_a_bad_body_answers_400(body: bytes) -> None:
    w = await answered()
    response = await call(
        w.chat, "POST", FIND, content=body, headers={"content-type": "application/json"}
    )
    assert (response.status_code, response.json()["code"]) == (400, "invalid_request")


async def test_without_a_trace_store_only_the_audit_steps_show() -> None:
    w = await answered()
    w.chat = dataclasses.replace(w.chat, traces=None)
    trace = await find(w)
    assert labels(trace) == ["Weave", "Weave"]
    assert noted(trace, "not available")


async def test_a_lost_database_answers_503() -> None:
    w = await answered()
    assert isinstance(w.chat.traces, FakeTraceStore)
    w.chat.traces.broken = True
    response = await call(w.chat, "POST", FIND, json={"requestId": str(MESSAGE)})
    assert (response.status_code, response.json()["code"]) == (503, "audit_unavailable")


async def test_a_database_outage_through_the_real_adapters_answers_503() -> None:
    w = await answered()
    for lost in (
        dataclasses.replace(w.chat, audit_reader=vault.create_audit_reader(LOST)),
        dataclasses.replace(w.chat, traces=vault.create_trace_store(LOST)),
    ):
        response = await call(lost, "POST", FIND, json={"requestId": str(MESSAGE)})
        assert (response.status_code, response.json()["code"]) == (503, "audit_unavailable")


async def test_each_trace_read_reports_an_outage_as_a_connection_error() -> None:
    store = vault.create_trace_store(LOST)
    roles = frozenset({"auditor"})
    with pytest.raises(ConnectionError):
        await store.model_calls(ORG, roles, "ab", NOW - timedelta(minutes=1), NOW)
    with pytest.raises(ConnectionError):
        await store.calls_for_message(ORG, roles, MESSAGE)
    with pytest.raises(ConnectionError):
        await store.shield_decisions(ORG, roles, MESSAGE)
