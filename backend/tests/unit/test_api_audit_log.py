"""Monitoring & audit > Audit log routes on fakes: who may read, labels, paging, SIEM status and
the audited CSV export. The Postgres path is tests/integration/test_audit_reader.py."""

from __future__ import annotations

import csv
import dataclasses
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn, cast
from uuid import UUID, uuid4

import httpx
import jsonschema
import pytest
import yaml
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.unit.test_api_chat import ORG, services
from utinix.api.app import create_app
from utinix.api.dev_identity import Principal
from utinix.api.wiring import ChatServices
from utinix.vault import api as vault
from utinix.vault.fakes import FakeAuditReader, FakeAuditRepository, FakeStaffDirectory
from utinix.vault.ports import (
    ActorKind,
    AuditOutcome,
    AuditRecord,
    DetailValue,
    SiemState,
    StaffName,
)

ADMIN = Path(__file__).parents[3] / "contracts" / "openapi" / "admin.yaml"
ME = str(uuid4())  # the auditor's staff record
PRIYA = str(uuid4())
NOW = datetime.now(UTC)


async def base() -> ChatServices:
    return await services()


def principal(*roles: str) -> Principal:
    return Principal(ME, ORG, frozenset(), roles=frozenset(roles), display_name="Kavita Iyer")


def record(  # noqa: PLR0913 - a test row builder: every field has a default
    chat: ChatServices,
    seq: int,
    *,
    actor: str | None = PRIYA,
    kind: ActorKind = "user",
    action: str = "chat.answer.started",
    outcome: AuditOutcome = "success",
    ago: timedelta = timedelta(hours=1),
    details: dict[str, DetailValue] | None = None,
) -> AuditRecord:
    return AuditRecord(
        org_id=ORG,
        seq=seq,
        at=NOW - ago,
        actor_kind=kind,
        actor_hmac=chat.actor_hmac_for(actor) if actor and kind == "user" else None,
        action=action,
        object_type="chat.message",
        object_id=f"m-{seq}",
        outcome=outcome,
        request_id=UUID(int=seq),
        details=details or {},
        prev_hash="0" * 64,
        hash=f"{seq:064x}",
    )


@dataclasses.dataclass
class World:
    chat: ChatServices
    reader: FakeAuditReader
    staff: FakeStaffDirectory
    audit: FakeAuditRepository


async def world(*roles: str, records: int = 0) -> World:
    chat = await base()
    reader = FakeAuditReader()
    staff = FakeStaffDirectory({ORG: [StaffName(PRIYA, "Priya Sen")]})
    audit = FakeAuditRepository()
    chat = dataclasses.replace(
        chat, audit_reader=reader, staff=staff, audit=audit,
        principal=principal(*(roles or ("auditor",))),
    )  # fmt: skip
    reader.records = [record(chat, s) for s in range(1, records + 1)]
    return World(chat, reader, staff, audit)


async def call(chat: ChatServices, method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


def schema(name: str) -> dict[str, Any]:
    spec = cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))
    return {"$ref": f"#/components/schemas/{name}", "components": spec["components"]}


# ------------------------------------------------------------------------------------ access


@pytest.mark.parametrize("role", ["platform_admin", "knowledge_owner", "budget_owner"])
async def test_roles_without_view_audit_log_are_refused(role: str) -> None:
    w = await world(role, records=2)
    for method, path in (
        ("GET", "/admin/v1/monitoring/audit"),
        ("POST", "/admin/v1/monitoring/audit/actions/siem-status"),
        ("POST", "/admin/v1/monitoring/audit/actions/export"),
    ):
        response = await call(w.chat, method, path)
        assert response.status_code == 403, (role, path)
    assert w.reader.queries == [], "nothing is read for a refused caller"


@pytest.mark.parametrize("role", ["auditor", "security_admin"])
async def test_auditors_and_security_admins_may_read(role: str) -> None:
    w = await world(role, records=1)
    response = await call(w.chat, "GET", "/admin/v1/monitoring/audit")
    assert response.status_code == 200


async def test_without_a_reader_the_routes_answer_503() -> None:
    w = await world(records=1)
    chat = dataclasses.replace(w.chat, audit_reader=None)
    response = await call(chat, "GET", "/admin/v1/monitoring/audit")
    assert response.status_code == 503
    assert response.json()["code"] == "audit_unavailable"


async def test_a_lost_audit_store_answers_503() -> None:
    w = await world(records=1)
    w.reader.broken = True
    response = await call(w.chat, "GET", "/admin/v1/monitoring/audit")
    assert (response.status_code, response.json()["code"]) == (503, "audit_unavailable")


class LostEngine:
    """An engine whose server is gone: SQLAlchemy raises its own error, not ConnectionError."""

    def begin(self) -> NoReturn:
        raise OperationalError("SELECT 1", {}, Exception("server closed the connection"))


LOST = cast("AsyncEngine", LostEngine())


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/admin/v1/monitoring/audit"),
        ("POST", "/admin/v1/monitoring/audit/actions/siem-status"),
        ("POST", "/admin/v1/monitoring/audit/actions/export"),
    ],
)
async def test_a_database_outage_through_the_real_reader_answers_503(
    method: str, path: str
) -> None:
    w = await world(records=1)
    chat = dataclasses.replace(w.chat, audit_reader=vault.create_audit_reader(LOST))
    response = await call(chat, method, path)
    assert (response.status_code, response.json()["code"]) == (503, "audit_unavailable")
    assert w.audit.events == [], "no export is recorded when none was made"


async def test_an_outage_while_reading_names_answers_503() -> None:
    w = await world(records=1)
    chat = dataclasses.replace(w.chat, staff=vault.create_staff_directory(LOST))
    response = await call(chat, "GET", "/admin/v1/monitoring/audit")
    assert (response.status_code, response.json()["code"]) == (503, "audit_unavailable")


# ------------------------------------------------------------------------------------ listing


async def test_rows_are_newest_first_labelled_and_match_the_contract() -> None:
    w = await world()
    w.reader.records = [
        record(w.chat, 1, actor=PRIYA),
        record(w.chat, 2, actor=None, kind="system", action="alert.raise"),
        record(w.chat, 3, actor=ME, action="audit.export", details={"ip": "10.20.6.2"}),
        record(w.chat, 4, actor=str(uuid4())),  # someone no longer in the directory
    ]
    response = await call(w.chat, "GET", "/admin/v1/monitoring/audit")
    assert response.status_code == 200
    body = response.json()
    jsonschema.validate(body, schema("AuditList"))
    rows = body["items"]
    assert [r["id"] for r in rows] == ["4", "3", "2", "1"]
    assert [r["actor"] for r in rows] == ["Unknown user", "Kavita Iyer", "System", "Priya Sen"]
    assert rows[1]["ip"] == "10.20.6.2"
    assert rows[0]["ip"] == "—"
    assert rows[3]["target"] == "chat.message m-1"
    assert (body["total"], body["totalCapped"]) == (4, False)
    assert "nextCursor" not in body


async def test_the_actor_hash_never_reaches_the_browser() -> None:
    w = await world(records=2)
    response = await call(w.chat, "GET", "/admin/v1/monitoring/audit")
    assert w.chat.actor_hmac_for(PRIYA) not in response.text


async def test_time_is_shown_in_ist() -> None:
    w = await world()
    at = (NOW - timedelta(days=1)).replace(hour=9, minute=1, second=0, microsecond=0)
    w.reader.records = [dataclasses.replace(record(w.chat, 1), at=at)]  # 09:01 UTC
    response = await call(w.chat, "GET", "/admin/v1/monitoring/audit")
    assert response.json()["items"][0]["time"].endswith(" 14:31")


async def test_pages_follow_the_cursor() -> None:
    w = await world(records=5)
    first = (await call(w.chat, "GET", "/admin/v1/monitoring/audit?limit=2")).json()
    assert [r["id"] for r in first["items"]] == ["5", "4"]
    assert first["nextCursor"] == "4"
    second = (
        await call(
            w.chat, "GET", f"/admin/v1/monitoring/audit?limit=2&cursor={first['nextCursor']}"
        )
    ).json()
    assert [r["id"] for r in second["items"]] == ["3", "2"]
    assert first["total"] == second["total"] == 5


async def test_the_window_follows_days() -> None:
    w = await world()
    w.reader.records = [record(w.chat, 1, ago=timedelta(days=20)), record(w.chat, 2)]
    week = (await call(w.chat, "GET", "/admin/v1/monitoring/audit")).json()
    month = (await call(w.chat, "GET", "/admin/v1/monitoring/audit?days=30")).json()
    assert [r["id"] for r in week["items"]] == ["2"]
    assert [r["id"] for r in month["items"]] == ["2", "1"]


async def test_search_matches_the_event_or_a_persons_name() -> None:
    w = await world()
    w.reader.records = [
        record(w.chat, 1, actor=PRIYA, action="relay.approve"),
        record(w.chat, 2, actor=ME, action="guardrail.update"),
    ]
    by_event = (await call(w.chat, "GET", "/admin/v1/monitoring/audit?q=GUARDRAIL")).json()
    by_name = (await call(w.chat, "GET", "/admin/v1/monitoring/audit?q=priya")).json()
    assert [r["id"] for r in by_event["items"]] == ["2"]
    assert [r["id"] for r in by_name["items"]] == ["1"]


@pytest.mark.parametrize(
    "query", ["days=5", "days=x", "limit=0", "limit=201", "cursor=abc", "q=" + "x" * 81, "q=%20"]
)
async def test_bad_parameters_answer_400(query: str) -> None:
    w = await world(records=1)
    response = await call(w.chat, "GET", f"/admin/v1/monitoring/audit?{query}")
    assert (response.status_code, response.json()["code"]) == (400, "invalid_request")


async def test_names_are_looked_up_once_for_several_reads() -> None:
    w = await world(records=1)
    app = create_app(w.chat)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for _ in range(3):
            assert (await client.get("/admin/v1/monitoring/audit")).status_code == 200
    assert w.staff.calls == 1


# ------------------------------------------------------------------------------------ SIEM status


@pytest.mark.parametrize(
    ("state", "ok", "fragment"),
    [
        (SiemState(0, 0, None, None, None), True, "No audit events yet"),
        (SiemState(9, 9, NOW - timedelta(minutes=1), None, None), True, "every audit event"),
        (SiemState(9, 9, None, None, None), True, "Nothing has been sent yet"),
        (SiemState(9, 5, NOW - timedelta(minutes=2), None, None), True, "4 events on their way"),
        (SiemState(9, 5, NOW - timedelta(hours=2), NOW, "siem_unreachable"), False,
         "Last error: siem_unreachable"),
        (SiemState(3, 0, None, NOW, "siem_tls"), False, "Nothing has been sent yet"),
    ],
)  # fmt: skip
async def test_siem_status_says_whether_the_siem_is_keeping_up(
    state: SiemState, ok: bool, fragment: str
) -> None:
    w = await world()
    w.reader.siem[ORG] = state
    response = await call(w.chat, "POST", "/admin/v1/monitoring/audit/actions/siem-status")
    body = response.json()
    jsonschema.validate(body, schema("SiemStatus"))
    assert body["ok"] is ok
    assert fragment in body["message"]
    assert body["behind"] == state.behind


# ------------------------------------------------------------------------------------ export


async def test_the_export_is_csv_and_is_itself_audited() -> None:
    w = await world(records=3)
    response = await call(
        w.chat, "POST", "/admin/v1/monitoring/audit/actions/export", json={"days": 30}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0][:3] == ["seq", "time_ist", "actor"]
    assert [r[0] for r in rows[1:]] == ["3", "2", "1"]
    (event,) = w.audit.events
    assert (event.action, event.object_type, event.actor_hmac) == (
        "audit.export", "audit.log", w.chat.actor_hmac_for(ME),
    )  # fmt: skip
    assert event.details == {"days": 30, "rows": 3, "searched": False}


async def test_a_name_that_looks_like_a_formula_is_exported_as_text() -> None:
    w = await world(records=1)
    w.staff.people[ORG] = [StaffName(PRIYA, '=HYPERLINK("http://x")')]
    response = await call(w.chat, "POST", "/admin/v1/monitoring/audit/actions/export")
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[1][2].startswith("'=")


async def test_no_export_without_an_audit_writer() -> None:
    w = await world(records=1)
    chat = dataclasses.replace(w.chat, audit=None)
    response = await call(chat, "POST", "/admin/v1/monitoring/audit/actions/export")
    assert (response.status_code, response.json()["code"]) == (503, "audit_unavailable")


async def test_a_failed_audit_write_stops_the_export() -> None:
    w = await world(records=1)
    w.audit.broken = True
    response = await call(w.chat, "POST", "/admin/v1/monitoring/audit/actions/export")
    assert response.status_code == 503
    assert "chat.message" not in response.text


@pytest.mark.parametrize(
    "body", [b"not json", b"[]", b'{"user_id": "x"}', b'{"days": 3}', b'{"q": ""}']
)
async def test_a_bad_export_body_answers_400(body: bytes) -> None:
    w = await world(records=1)
    response = await call(
        w.chat, "POST", "/admin/v1/monitoring/audit/actions/export",
        content=body, headers={"content-type": "application/json"},
    )  # fmt: skip
    assert (response.status_code, response.json()["code"]) == (400, "invalid_request")
    assert w.audit.events == []
