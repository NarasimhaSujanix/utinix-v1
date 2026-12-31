"""The audit log's readers against real Postgres: `utinix_auditor` on utinix_audit, and display
names from utinix_main as `utinix_api`."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_audit_database import (
    audit_engine,  # noqa: F401  # pyright: ignore[reportUnusedImport] - pytest fixture used by name
)
from utinix.vault import api as vault
from utinix.vault.ports import AuditEvent, AuditQuery

pytestmark = pytest.mark.integration

LOGINS = {
    "auditor": ("reader_auditor_test", "reader-auditor-test-only", "utinix_auditor"),
    "writer": ("reader_writer_test", "reader-writer-test-only", "utinix_audit_writer"),
    "shipper": ("reader_shipper_test", "reader-shipper-test-only", "utinix_audit_shipper"),
}
HMAC = "k3J9xQ2mT8vW1zYb"
OTHER = "Zq8vN2mT8vW1zYbX"
WEEK = datetime.now(UTC) - timedelta(days=7)


@pytest.fixture(scope="module")
def urls(audit_engine: Engine) -> Iterator[dict[str, str]]:  # noqa: F811 - pytest fixture injection
    out: dict[str, str] = {}
    with audit_engine.begin() as c:
        for key, (login, password, role) in LOGINS.items():
            c.execute(text(f"DROP ROLE IF EXISTS {login}"))
            c.execute(text(f"CREATE ROLE {login} LOGIN PASSWORD '{password}' IN ROLE {role}"))
            url = make_url(str(audit_engine.url)).set(username=login, password=password)
            out[key] = url.render_as_string(hide_password=False)
    yield out
    with audit_engine.begin() as c:
        for login, _, _ in LOGINS.values():
            c.execute(text(f"DROP ROLE {login}"))


@pytest.fixture
async def engines(urls: dict[str, str]) -> AsyncIterator[dict[str, AsyncEngine]]:
    made = {key: vault.create_engine(url) for key, url in urls.items()}
    yield made
    for engine in made.values():
        await engine.dispose()


async def _write(
    engine: AsyncEngine, org: uuid.UUID, action: str, *, actor: str = HMAC, obj: str = "m-1"
) -> None:
    await vault.create_audit_repository(engine).record(
        AuditEvent(org_id=org, action=action, object_type="chat.message", outcome="success",
                   actor_kind="user", actor_hmac=actor, object_id=obj)
    )  # fmt: skip


async def test_an_auditor_reads_only_their_org_newest_first(
    engines: dict[str, AsyncEngine],
) -> None:
    mine, other = uuid.uuid4(), uuid.uuid4()
    for action in ("chat.answer.started", "chat.answer.answered", "audit.export"):
        await _write(engines["writer"], mine, action)
    await _write(engines["writer"], other, "chat.answer.started")
    reader = vault.create_audit_reader(engines["auditor"])
    page = await reader.page(AuditQuery(org_id=mine, since=WEEK))
    assert [r.seq for r in page.records] == [3, 2, 1]
    assert {r.org_id for r in page.records} == {mine}
    assert (page.total, page.total_capped) == (3, False)
    assert page.records[0].hash != ""
    assert page.records[0].prev_hash == page.records[1].hash


async def test_filters_cursor_and_literal_wildcards(engines: dict[str, AsyncEngine]) -> None:
    org = uuid.uuid4()
    await _write(engines["writer"], org, "guardrail.update", obj="rule_100")
    await _write(engines["writer"], org, "relay.approve", actor=OTHER, obj="x")
    await _write(engines["writer"], org, "chat.answer.started", obj="m-9")
    reader = vault.create_audit_reader(engines["auditor"])

    by_event = await reader.page(AuditQuery(org_id=org, since=WEEK, text="GUARDRAIL"))
    assert [r.action for r in by_event.records] == ["guardrail.update"]
    # LIKE's wildcards are taken literally: unescaped, "u_d" would match "upd" in
    # "guardrail.update" and "r%" would match nearly everything.
    for wildcard in ("u_d", "r%"):
        found = await reader.page(AuditQuery(org_id=org, since=WEEK, text=wildcard))
        assert found.records == [], wildcard
    literal = await reader.page(AuditQuery(org_id=org, since=WEEK, text="e_1"))
    assert [r.action for r in literal.records] == ["guardrail.update"]  # "rule_100"
    by_actor = await reader.page(
        AuditQuery(org_id=org, since=WEEK, text="nobody-matches", actors=frozenset({OTHER}))
    )
    assert [r.action for r in by_actor.records] == ["relay.approve"]
    older = await reader.page(AuditQuery(org_id=org, since=WEEK, limit=5, before_seq=3))
    assert [r.seq for r in older.records] == [2, 1]
    assert older.total == 3, "the count ignores the cursor"
    future = await reader.page(AuditQuery(org_id=org, since=datetime.now(UTC) + timedelta(1)))
    assert (future.records, future.total) == ([], 0)


async def test_the_reader_cannot_write(engines: dict[str, AsyncEngine]) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        await _write(engines["auditor"], uuid.uuid4(), "audit.export")


async def test_siem_state_follows_the_shippers_cursor(engines: dict[str, AsyncEngine]) -> None:
    org = uuid.uuid4()
    reader = vault.create_audit_reader(engines["auditor"])
    nothing = await reader.siem_state(org)
    assert (nothing.head, nothing.sent, nothing.behind) == (0, 0, 0)
    for _ in range(3):
        await _write(engines["writer"], org, "chat.answer.started")
    waiting = await reader.siem_state(org)
    assert (waiting.head, waiting.sent, waiting.behind) == (3, 0, 3)
    feed = vault.create_audit_feed(engines["shipper"])
    await feed.positions()
    await feed.note_failure(org, "siem_unreachable")
    failed = await reader.siem_state(org)
    assert (failed.behind, failed.last_error_code) == (3, "siem_unreachable")
    await feed.acknowledge(org, 2)
    sent = await reader.siem_state(org)
    assert (sent.sent, sent.behind, sent.last_error_code) == (2, 1, None)
    assert sent.sent_at is not None


async def test_staff_names_come_from_the_callers_org_only(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    orgs: list[uuid.UUID] = []
    with migrated_engine.begin() as conn:
        for name in ("Priya Sen", "Someone Else"):
            org_id = conn.execute(
                text("INSERT INTO identity.org (name, slug) VALUES ('DISCOM', :s) RETURNING id"),
                {"s": f"org-{uuid.uuid4().hex[:8]}"},
            ).scalar_one()
            conn.execute(
                text("INSERT INTO identity.app_user (org_id, idp_subject, display_name) "
                     "VALUES (:o, :s, :n)"),
                {"o": org_id, "s": uuid.uuid4().hex, "n": name},
            )  # fmt: skip
            orgs.append(org_id)
    staff = vault.create_staff_directory(api_engine)
    names = await staff.names(orgs[0])
    assert [n.display_name for n in names] == ["Priya Sen"]
    assert uuid.UUID(names[0].user_id)


# ------------------------------------------------------------------------------------ traces


async def test_one_requests_events_are_read_by_request_or_message_id(
    engines: dict[str, AsyncEngine],
) -> None:
    org, message = uuid.uuid4(), uuid.uuid4()
    for action in ("chat.answer.started", "chat.answer.answered"):
        await _write(engines["writer"], org, action, obj=str(message))
    await _write(engines["writer"], org, "chat.answer.started", obj="m-other")
    await _write(engines["writer"], uuid.uuid4(), "chat.answer.started", obj=str(message))
    reader = vault.create_audit_reader(engines["auditor"])
    events = await reader.for_request(org, message)
    assert [e.action for e in events] == ["chat.answer.started", "chat.answer.answered"]
    assert await reader.for_request(uuid.uuid4(), message) == []


def _seed_trace(migrated_engine: Engine, org: uuid.UUID, request: uuid.UUID) -> datetime:
    """A request-log row and a Shield decision, written as the table owner (as Conduit would)."""
    at = datetime.now(UTC).replace(microsecond=0)
    with migrated_engine.begin() as conn:
        for who, offset in ((HMAC_HEX, 0), (HMAC_HEX, -600), ("ab" * 32, 0)):
            conn.execute(
                text("INSERT INTO gateway.gateway_request (request_id, org_id, started_at, route, "
                     "alias, model, user_hmac, reserved_tokens, prompt_tokens, completion_tokens, "
                     "latency_ms, first_token_ms, outcome) VALUES (:r, :o, :t, 'general', "
                     "'general', 'qwen3-32b', :u, 1000, 900, 212, 1600, 180, 'ok')"),
                {"r": uuid.uuid4(), "o": org, "t": at + timedelta(seconds=offset), "u": who},
            )  # fmt: skip
        conn.execute(
            text("INSERT INTO governance.shield_decision (org_id, at, request_id, stage, rule, "
                 "action, mode) VALUES (:o, :t, :r, 'ingress', 'consumer_number', 'mask', "
                 "'enforce')"),
            {"o": org, "t": at, "r": request},
        )  # fmt: skip
    return at


HMAC_HEX = "0f" * 32


async def test_trace_reads_follow_rls_by_org_and_role(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, request = uuid.uuid4(), uuid.uuid4()
    at = _seed_trace(migrated_engine, org, request)
    store = vault.create_trace_store(api_engine)
    window = (at - timedelta(seconds=5), at + timedelta(seconds=5))
    auditor = frozenset({"auditor"})

    calls = await store.model_calls(org, auditor, HMAC_HEX, *window)
    assert [(c.alias, c.latency_ms, c.completion_tokens) for c in calls] == [("general", 1600, 212)]
    assert await store.model_calls(uuid.uuid4(), auditor, HMAC_HEX, *window) == []
    assert await store.model_calls(org, frozenset({"security_admin"}), HMAC_HEX, *window) == []

    decisions = await store.shield_decisions(org, auditor, request)
    assert [(d.stage, d.rule, d.action) for d in decisions] == [
        ("ingress", "consumer_number", "mask")
    ]
    assert await store.shield_decisions(org, frozenset({"budget_owner"}), request) == []
    assert await store.shield_decisions(uuid.uuid4(), auditor, request) == []


async def test_model_calls_are_matched_by_message_and_old_rows_by_person(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    """Two questions by one person within a second, and one row from before migration 0023."""
    org, first, second = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    at = datetime.now(UTC).replace(microsecond=0)
    rows = ((first, 0, 100), (second, 400, 200), (second, 800, 300), (None, 600, 400))
    with migrated_engine.begin() as conn:
        for message, offset, latency in rows:
            conn.execute(
                text("INSERT INTO gateway.gateway_request (request_id, org_id, started_at, route, "
                     "alias, model, user_hmac, reserved_tokens, prompt_tokens, completion_tokens, "
                     "latency_ms, first_token_ms, outcome, message_id) VALUES (:r, :o, :t, "
                     "'general', 'general', 'qwen3-32b', :u, 1000, 900, 212, :l, 50, 'ok', :m)"),
                {"r": uuid.uuid4(), "o": org, "t": at + timedelta(milliseconds=offset),
                 "u": HMAC_HEX, "l": latency, "m": message},
            )  # fmt: skip
    store = vault.create_trace_store(api_engine)
    auditor, window = frozenset({"auditor"}), (at - timedelta(seconds=5), at + timedelta(seconds=5))

    async def found(message: uuid.UUID) -> list[int]:
        return [c.latency_ms for c in await store.calls_for_message(org, auditor, message)]

    assert await found(first) == [100]
    assert await found(second) == [200, 300]
    old = await store.model_calls(org, auditor, HMAC_HEX, *window)
    assert [c.latency_ms for c in old] == [400], "a call that names its message is left out"

    assert await store.calls_for_message(uuid.uuid4(), auditor, first) == []
    assert await store.model_calls(uuid.uuid4(), auditor, HMAC_HEX, *window) == []
    assert await store.calls_for_message(org, frozenset({"security_admin"}), first) == []
