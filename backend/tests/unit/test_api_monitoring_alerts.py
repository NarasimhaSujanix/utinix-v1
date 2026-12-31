"""Monitoring & audit > Alerts: the routes, and the client against a small local HTTP server."""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from utinix.api import monitoring_alerts as m
from utinix.api.app import create_app
from utinix.keystone import Principal
from utinix.pulse.alerts import (
    ACKNOWLEDGED_FOR,
    Acknowledgement,
    AlertState,
    CurrentAlert,
    LoadedRule,
    LocalAlertCentre,
    loopback,
)
from utinix.vault.ports import AuditEvent
from utinix_server.main import alerts_from_env

NOW = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
ALERT = "00112233445566aa"
DOWN = CurrentAlert(ALERT, "ModelServerDown", "critical", "Model server vega is not answering",
                    NOW - timedelta(minutes=12), None)  # fmt: skip
RULE = LoadedRule("ModelQueueBacklog", "warning", "{{ $value }} requests queued on {{ $labels.s }}",
                  "max by (server)\n  (waiting) > 8", 300)  # fmt: skip
STATE = AlertState([DOWN], watchdog=True, rules=[RULE], emails=False)


class FakeCentre:
    def __init__(self, state: AlertState = STATE, *, down: bool = False) -> None:
        self.now, self.down = state, down
        self.silences: list[str] = []
        self.withdrawn: list[str] = []

    async def state(self) -> AlertState:
        if self.down:
            raise ConnectionError
        return self.now

    async def acknowledge(self, alert_id: str) -> Acknowledgement | None:
        if self.down:
            raise ConnectionError
        if alert_id not in {a.id for a in self.now.alerts}:
            return None
        created = not self.silences
        if created:
            self.silences.append("s-1")
        return Acknowledgement("s-1", created)

    async def withdraw(self, silence_id: str) -> None:
        self.withdrawn.append(silence_id)


class FakeAuditLog:
    def __init__(self, *, fails: bool = False) -> None:
        self.events: list[AuditEvent] = []
        self.fails = fails

    async def record(self, event: AuditEvent) -> None:
        if self.fails:
            raise RuntimeError("audit database is gone")
        self.events.append(event)


def _hmac(who: Principal) -> str:
    del who
    return "h" * 43


async def _call(
    centre: FakeCentre | None, role: str, method: str, path: str, audit: FakeAuditLog | None = None
) -> httpx.Response:
    app = create_app(alerts=centre)
    app.state.chat = SimpleNamespace(audit=audit, actor_hmac=_hmac)
    app.state.dev_principal = Principal(
        user_id=str(uuid.uuid4()), org_id=uuid.uuid4(), groups=frozenset(), roles=frozenset({role})
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path)


ACK = m.ACKNOWLEDGE_PATH.format(alertId=ALERT)


def test_the_page_puts_open_critical_alerts_first_in_plain_words() -> None:
    until = NOW + timedelta(hours=1)
    acknowledged = replace(DOWN, id="b" * 16, silenced_until=until, since=NOW - timedelta(days=3))
    slow = CurrentAlert("c" * 16, "SearchSlow", "warning", "Search is slow", NOW, None)
    view = m.alerts_view(replace(STATE, alerts=[slow, acknowledged, DOWN]), NOW)
    assert [(r.level, r.title, r.time, r.status) for r in view.alerts] == [
        ("crit", "Model server down", "12m ago", "Open"),
        ("crit", "Model server down", "28 Dec", "Acknowledged"),
        ("warn", "Search slow", "0m ago", "Open"),
    ]
    assert view.alerts[1].note.endswith("No reminders until 12:30 IST")
    rule = view.rules[0]
    assert rule.rule == "Model queue backlog: … requests queued on …"
    assert rule.threshold == "max by (server) (waiting) > 8 for 5 min"
    assert rule.notify == "This page and Grafana only"
    assert m.alerts_view(replace(STATE, emails=True), NOW).rules[0].notify == "Email"


def test_a_missing_watchdog_is_never_shown_as_all_well() -> None:
    view = m.alerts_view(AlertState([], watchdog=False, rules=[], emails=False), NOW)
    assert [(r.level, r.status) for r in view.alerts] == [("crit", "Not reporting")]


@pytest.mark.parametrize(
    ("role", "read", "acknowledge"),
    [("platform_admin", 200, 200), ("security_admin", 200, 200), ("auditor", 200, 403),
     ("budget_owner", 200, 403), ("member", 403, 403)],
)  # fmt: skip
async def test_who_may_read_and_acknowledge(role: str, read: int, acknowledge: int) -> None:
    centre = FakeCentre()
    assert (await _call(centre, role, "GET", m.ALERTS_PATH)).status_code == read
    response = await _call(centre, role, "POST", ACK, FakeAuditLog())
    assert response.status_code == acknowledge
    assert bool(centre.silences) == (acknowledge == 200)


async def test_acknowledging_is_audited_once_and_twice_is_fine() -> None:
    centre, audit = FakeCentre(), FakeAuditLog()
    first = await _call(centre, "platform_admin", "POST", ACK, audit)
    again = await _call(centre, "platform_admin", "POST", ACK, audit)
    assert first.json()["message"] == "Acknowledged. No reminders for 4 hours"
    assert again.json()["message"] == "Already acknowledged"
    assert [(e.action, e.object_id, e.outcome) for e in audit.events] == [
        ("alert.acknowledged", ALERT, "success")
    ]


async def test_an_acknowledgement_that_cannot_be_audited_is_taken_back() -> None:
    centre = FakeCentre()
    response = await _call(centre, "platform_admin", "POST", ACK, FakeAuditLog(fails=True))
    assert (response.status_code, centre.withdrawn) == (503, ["s-1"])
    # Somebody else's acknowledgement is not touched.
    centre.withdrawn.clear()
    await _call(centre, "platform_admin", "POST", ACK, FakeAuditLog(fails=True))
    assert centre.withdrawn == []
    untouched = FakeCentre()
    response = await _call(untouched, "platform_admin", "POST", ACK, None)
    assert (response.status_code, untouched.silences) == (503, [])


async def test_no_alert_server_is_an_error_not_an_empty_page() -> None:
    for centre in (None, FakeCentre(down=True)):
        for method, path in (("GET", m.ALERTS_PATH), ("POST", ACK)):
            response = await _call(centre, "platform_admin", method, path, FakeAuditLog())
            assert (response.status_code, response.json()["code"]) == (503, "alerts_unavailable")
    gone = await _call(FakeCentre(), "platform_admin", "POST", ACK.replace("aa", "bb"),
                       FakeAuditLog())  # fmt: skip
    assert (gone.status_code, gone.json()["code"]) == (404, "alert_not_found")


# ---- the client -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    ["http://192.168.0.127:19093", "http://localhost:19093", "https://127.0.0.1:19093",
     "http://127.0.0.1", "http://127.0.0.1:19093/x", "http://127.0.0.1.example.in:80",
     "http://127.0.0.1@example.in:80", "http://0.0.0.0:19093", "file:///etc/passwd"],
)  # fmt: skip
def test_only_this_machine_is_allowed(url: str) -> None:
    with pytest.raises(ValueError, match="alert servers"):
        loopback(url)
    with pytest.raises(ValueError, match="alert servers"):
        alerts_from_env({"UTINIX_ALERTS": "1", "UTINIX_ALERTMANAGER_URL": url})


def test_alerts_are_off_until_switched_on() -> None:
    assert loopback("http://127.0.0.1:19093") == ("127.0.0.1", 19093)
    assert loopback("http://[::1]:19093/") == ("::1", 19093)
    assert alerts_from_env({}) is None
    assert alerts_from_env({"UTINIX_ALERTS": "1"}) is not None


class _Servers(ThreadingHTTPServer):
    answers: dict[tuple[str, str], Any]
    posted: list[Any]
    status: int


class _Handler(BaseHTTPRequestHandler):
    def _answer(self) -> None:
        server = cast("_Servers", self.server)
        length = int(self.headers.get("Content-Length") or 0)
        if self.command == "POST":
            server.posted.append(json.loads(self.rfile.read(length)))
        path = self.path.split("?")[0]
        if self.command == "DELETE":
            server.posted.append(path)
        raw = json.dumps(server.answers.get((self.command, path), None)).encode()
        self.send_response(server.status)
        self.send_header("Location", "http://example.in/")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_DELETE = _answer

    def log_message(self, format: str, *args: Any) -> None:
        del format, args


def _alert(name: str, severity: str, fingerprint: str, silenced: list[str]) -> dict[str, Any]:
    return {
        "labels": {"alertname": name, "severity": severity, "server": 'a"b'},
        "annotations": {"summary": f"{name} summary"},
        "startsAt": "2026-12-31T05:48:00.123456789Z",
        "fingerprint": fingerprint,
        "status": {"state": "active", "silencedBy": silenced, "inhibitedBy": []},
    }


@pytest.fixture
def servers() -> Iterator[_Servers]:
    server = _Servers(("127.0.0.1", 0), _Handler)
    server.posted, server.status = [], 200
    rules = [
        {"name": n, "query": "up == 0", "duration": 120, "labels": {"severity": s},
         "annotations": {"summary": "x"}}
        for n, s in (("ApiDown", "critical"), ("Watchdog", "none"))
    ]  # fmt: skip
    server.answers = {
        ("GET", "/api/v2/alerts"): [
            _alert("ApiDown", "critical", ALERT, []),
            _alert("SearchSlow", "warning", "b" * 16, ["s-9"]),
            _alert("Watchdog", "none", "c" * 16, []),
        ],
        ("GET", "/api/v2/silences"): [{"id": "s-9", "endsAt": "2026-12-31T09:00:00.000Z"}],
        ("GET", "/api/v2/receivers"): [{"name": "local"}, {"name": "email"}],
        ("GET", "/api/v1/rules"): {"data": {"groups": [{"rules": rules}]}},
        ("POST", "/api/v2/silences"): {"silenceID": "s-10"},
    }
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def _centre(server: _Servers) -> LocalAlertCentre:
    url = f"http://127.0.0.1:{server.server_address[1]}"
    return LocalAlertCentre(url, url)


async def test_the_client_reads_alerts_and_rules_and_hides_the_test_alert(
    servers: _Servers,
) -> None:
    state = await _centre(servers).state()
    assert [(a.name, a.silenced_until) for a in state.alerts] == [
        ("ApiDown", None), ("SearchSlow", datetime(2026, 12, 31, 9, 0, tzinfo=UTC)),
    ]  # fmt: skip
    assert state.watchdog
    assert state.emails
    assert [r.name for r in state.rules] == ["ApiDown"]


async def test_acknowledging_silences_that_alert_only_and_for_four_hours(
    servers: _Servers,
) -> None:
    centre = _centre(servers)
    assert await centre.acknowledge(ALERT) == Acknowledgement("s-10", created=True)
    silence = servers.posted[0]
    assert {x["name"]: x["value"] for x in silence["matchers"]} == {
        "alertname": "ApiDown", "severity": "critical", "server": 'a"b',
    }  # fmt: skip
    assert all(x["isEqual"] and not x["isRegex"] for x in silence["matchers"])
    starts, ends = (datetime.fromisoformat(silence[k]) for k in ("startsAt", "endsAt"))
    assert ends - starts == ACKNOWLEDGED_FOR
    # Already acknowledged, the test alert, gone, and not a fingerprint: nothing is silenced.
    assert await centre.acknowledge("b" * 16) == Acknowledgement("s-9", created=False)
    for other in ("c" * 16, "d" * 16, "../silences"):
        assert await centre.acknowledge(other) is None
    assert len(servers.posted) == 1
    await centre.withdraw("s/10")
    assert servers.posted[1] == "/api/v2/silence/s%2F10"


async def test_bad_answers_and_redirects_are_connection_errors(servers: _Servers) -> None:
    for status in (302, 500):
        servers.status = status
        with pytest.raises(ConnectionError):
            await _centre(servers).state()
    servers.status = 200
    servers.answers["GET", "/api/v2/alerts"] = [{"labels": {}}]
    with pytest.raises(ConnectionError):
        await _centre(servers).state()
