"""Current alerts and the loaded alert rules, for Monitoring & audit > Alerts.

Alertmanager holds the alerts and Prometheus the rules; both listen on 127.0.0.1 only and have
no login. This client therefore takes a loopback address and nothing else: it is not a way for
Pulse to reach the network, which stays with Cortex and Relay. It follows no redirect, uses no
proxy and reads a bounded answer.

Acknowledging is an Alertmanager silence for that one alert, with every label matched exactly.
It lasts four hours, the time after which Alertmanager would remind again: an alert still firing
then shows as open once more, so nobody can hush a fault for good with one click.
"""

from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Protocol, cast
from urllib.parse import quote, urlsplit

ALERTMANAGER_URL: Final = "http://127.0.0.1:19093"
PROMETHEUS_URL: Final = "http://127.0.0.1:19090"
ACKNOWLEDGED_FOR: Final = timedelta(hours=4)
TIMEOUT_SECONDS: Final = 3.0
MAX_ANSWER_BYTES: Final = 2 * 1024 * 1024
WATCHDOG: Final = "Watchdog"  # always firing; missing means alerting itself is broken
CREATED_BY: Final = "utinix-admin-console"  # who it was is in the audit log, as an HMAC
FINGERPRINT: Final = re.compile(r"^[0-9a-f]{16}$")


@dataclass(frozen=True, slots=True)
class CurrentAlert:
    id: str  # Alertmanager's fingerprint of the labels
    name: str
    severity: str
    summary: str
    since: datetime
    silenced_until: datetime | None


@dataclass(frozen=True, slots=True)
class LoadedRule:
    name: str
    severity: str
    summary: str
    query: str
    for_seconds: int


@dataclass(frozen=True, slots=True)
class AlertState:
    alerts: Sequence[CurrentAlert]
    watchdog: bool
    rules: Sequence[LoadedRule]
    emails: bool  # an email receiver is set up on this machine


@dataclass(frozen=True, slots=True)
class Acknowledgement:
    silence_id: str
    created: bool  # False: the alert was acknowledged already, by someone or by an earlier click


class AlertCentre(Protocol):
    """Errors reaching either server raise ConnectionError."""

    async def state(self) -> AlertState: ...

    async def acknowledge(self, alert_id: str) -> Acknowledgement | None:
        """Silence one firing alert, or None if it is not firing any more."""
        ...

    async def withdraw(self, silence_id: str) -> None:
        """Take an acknowledgement back."""
        ...


def loopback(url: str) -> tuple[str, int]:
    """Host and port of ``http://<loopback IP>:<port>``; ValueError for any other address."""
    parts = urlsplit(url)
    try:
        # A literal address: a name, even localhost, could resolve to another machine.
        local = ipaddress.ip_address(parts.hostname or "").is_loopback
    except ValueError:
        local = False
    if not local or parts.scheme != "http" or parts.port is None or parts.path not in {"", "/"}:
        raise ValueError("the alert servers must be http://127.0.0.1:<port>")
    return cast("str", parts.hostname), parts.port


def _call(server: tuple[str, int], method: str, path: str, body: object = None) -> Any:
    connection = http.client.HTTPConnection(*server, timeout=TIMEOUT_SECONDS)
    try:
        payload = None if body is None else json.dumps(body)
        connection.request(method, path, payload, {"Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read(MAX_ANSWER_BYTES + 1)
        if response.status != http.client.OK or len(raw) > MAX_ANSWER_BYTES:
            raise ConnectionError(f"alert server answered {response.status}")
        return json.loads(raw) if raw.strip() else None
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise ConnectionError(f"alert server: {type(error).__name__}") from None
    finally:
        connection.close()


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


def _alert(row: Mapping[str, Any], silences: Mapping[str, datetime]) -> CurrentAlert:
    labels = cast("dict[str, str]", row["labels"])
    ends = [silences[i] for i in row["status"]["silencedBy"] if i in silences]
    return CurrentAlert(
        id=row["fingerprint"],
        name=labels.get("alertname", ""),
        severity=labels.get("severity", ""),
        summary=row["annotations"].get("summary", ""),
        since=_time(row["startsAt"]),
        silenced_until=max(ends) if ends else None,
    )


def _rules(answer: Mapping[str, Any]) -> list[LoadedRule]:
    return [
        LoadedRule(
            name=rule["name"],
            severity=rule["labels"].get("severity", ""),
            summary=rule["annotations"].get("summary", ""),
            query=rule["query"],
            for_seconds=int(rule["duration"]),
        )
        for group in answer["data"]["groups"]
        for rule in group["rules"]
    ]


class LocalAlertCentre:
    """`AlertCentre` on the Alertmanager and Prometheus of this machine."""

    def __init__(
        self, alertmanager: str = ALERTMANAGER_URL, prometheus: str = PROMETHEUS_URL
    ) -> None:
        self._alertmanager = loopback(alertmanager)
        self._prometheus = loopback(prometheus)

    async def _read(self, path: str) -> Any:
        return await asyncio.to_thread(_call, self._alertmanager, "GET", path)

    async def state(self) -> AlertState:
        alerts, silences, receivers, rules = await asyncio.gather(
            self._read("/api/v2/alerts?inhibited=false"),
            self._read("/api/v2/silences"),
            self._read("/api/v2/receivers"),
            asyncio.to_thread(_call, self._prometheus, "GET", "/api/v1/rules?type=alert"),
        )
        try:
            ends = {s["id"]: _time(s["endsAt"]) for s in silences}
            found = [_alert(row, ends) for row in alerts]
            return AlertState(
                alerts=[a for a in found if a.severity != "none"],
                watchdog=any(a.name == WATCHDOG for a in found),
                rules=[r for r in _rules(rules) if r.severity != "none"],
                emails=any(r["name"] == "email" for r in receivers),
            )
        except (KeyError, TypeError, ValueError):
            raise ConnectionError("alert server: unexpected answer") from None

    async def acknowledge(self, alert_id: str) -> Acknowledgement | None:
        if not FINGERPRINT.match(alert_id):
            return None
        alerts = await self._read("/api/v2/alerts?inhibited=false")
        row = next((a for a in alerts if a.get("fingerprint") == alert_id), None)
        if row is None or row["labels"].get("severity") == "none":
            return None
        if row["status"]["silencedBy"]:
            return Acknowledgement(row["status"]["silencedBy"][0], created=False)
        now = datetime.now(UTC)
        silence = {
            "matchers": [
                {"name": name, "value": value, "isRegex": False, "isEqual": True}
                for name, value in sorted(row["labels"].items())
            ],
            "startsAt": now.isoformat(),
            "endsAt": (now + ACKNOWLEDGED_FOR).isoformat(),
            "createdBy": CREATED_BY,
            "comment": "Acknowledged in the admin console",
        }
        made = await asyncio.to_thread(
            _call, self._alertmanager, "POST", "/api/v2/silences", silence
        )
        return Acknowledgement(made["silenceID"], created=True)

    async def withdraw(self, silence_id: str) -> None:
        path = f"/api/v2/silence/{quote(silence_id, safe='')}"
        await asyncio.to_thread(_call, self._alertmanager, "DELETE", path)
