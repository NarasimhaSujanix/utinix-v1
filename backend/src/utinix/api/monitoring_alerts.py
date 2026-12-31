"""Monitoring & audit > Alerts (AD-MO, #324): what is wrong now, and which rules watch for it.

`contracts/openapi/admin.yaml` is the source of truth; a contract test asserts these models match.

- `GET /admin/v1/monitoring/alerts`: for every role with view-dashboards. Alerts describe the
  servers, never a person or a question, so they are the same for everyone on this machine.
- `POST /admin/v1/monitoring/alerts/{alertId}/actions/acknowledge`: needs manage-platform. It
  pauses the reminders for four hours and is written to the audit log; if that row cannot be
  written, the acknowledgement is taken back (I-11).

There is no route to add a rule: rules are reviewed files in `deploy/pulse/prometheus/rules`,
with tests, and a rule typed into a browser would have neither.

Owner: Pulse (Indra).
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Final, Literal, cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from utinix.api.auth import require_permission
from utinix.api.problems import problem_response
from utinix.api.wiring import ChatServices
from utinix.keystone import Permission
from utinix.pulse.alerts import (
    ACKNOWLEDGED_FOR,
    WATCHDOG,
    AlertCentre,
    AlertState,
    CurrentAlert,
    LoadedRule,
)
from utinix.vault.ports import AuditEvent, AuditRepository

_log = logging.getLogger("utinix.api.monitoring_alerts")

ALERTS_PATH: Final = "/admin/v1/monitoring/alerts"
ACKNOWLEDGE_PATH: Final = "/admin/v1/monitoring/alerts/{alertId}/actions/acknowledge"
IST: Final = timezone(timedelta(hours=5, minutes=30), "IST")

Level = Literal["crit", "warn", "info"]
Status = Literal["Open", "Acknowledged", "Not reporting"]
_LEVELS: Final[dict[str, Level]] = {"critical": "crit", "warning": "warn"}
_ORDER: Final[dict[Level, int]] = {"crit": 0, "warn": 1, "info": 2}
_WORDS: Final = re.compile(r"(?<=[a-z])(?=[A-Z])")
_TEMPLATE: Final = re.compile(r"\s*\{\{.*?\}\}\s*")


class AlertRow(BaseModel):
    id: str
    level: Level
    title: str
    note: str
    time: str
    status: Status


class AlertRule(BaseModel):
    id: str
    rule: str
    threshold: str
    notify: str


class AlertsView(BaseModel):
    alerts: list[AlertRow]
    rules: list[AlertRule]
    watch: list[str]
    channels: list[str]


class AlertAcknowledged(BaseModel):
    ok: bool
    message: str
    id: str


def _title(name: str) -> str:
    """`ModelServerDown` as "Model server down"."""
    return _WORDS.sub(" ", name).capitalize()


def _ago(then: datetime, now: datetime) -> str:
    minutes = max(0, int((now - then).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes}m ago"
    if minutes < 24 * 60:
        return f"{minutes // 60}h ago"
    local = then.astimezone(IST)
    return f"{local.day} {local:%b}"


def _row(alert: CurrentAlert, now: datetime) -> AlertRow:
    note = alert.summary
    if alert.silenced_until is not None:
        note = f"{note}. No reminders until {alert.silenced_until.astimezone(IST):%H:%M} IST"
    return AlertRow(
        id=alert.id,
        level=_LEVELS.get(alert.severity, "info"),
        title=_title(alert.name),
        note=note,
        time=_ago(alert.since, now),
        status="Open" if alert.silenced_until is None else "Acknowledged",
    )


def _rule(rule: LoadedRule, emails: bool) -> AlertRule:
    held = f" for {rule.for_seconds // 60} min" if rule.for_seconds >= 60 else ""
    return AlertRule(
        id=rule.name,
        # The summary is a template filled in when the rule fires; its gaps read as "…".
        rule=f"{_title(rule.name)}: {_TEMPLATE.sub(' … ', rule.summary).strip()}",
        threshold=f"{' '.join(rule.query.split())}{held}",
        notify="Email" if emails else "This page and Grafana only",
    )


def alerts_view(state: AlertState, now: datetime) -> AlertsView:
    rows = [
        _row(a, now)
        for a in sorted(state.alerts, key=lambda a: (a.silenced_until is not None, a.since))
    ]
    rows.sort(key=lambda r: _ORDER[r.level])  # stable: open before acknowledged within a level
    if not state.watchdog:
        # Without it an empty page would read as "all is well" while nothing is being watched.
        rows.insert(0, AlertRow(
            id=WATCHDOG, level="crit", title="Alerting is not working", time="now",
            note="The always-on test alert is missing, so real alerts may be missing too.",
            status="Not reporting",
        ))  # fmt: skip
    return AlertsView(
        alerts=rows, rules=[_rule(r, state.emails) for r in state.rules], watch=[], channels=[]
    )


def _unavailable(detail: str) -> JSONResponse:
    return problem_response(
        status_code=503, title="Alerts are not available", code="alerts_unavailable", detail=detail
    )


async def _audited(
    centre: AlertCentre, audit: AuditRepository, silence_id: str, event: AuditEvent
) -> bool:
    """Write the audit row, or take the acknowledgement back and say no."""
    try:
        await audit.record(event)
    except Exception as error:  # noqa: BLE001 - whatever failed, it must not stay unaudited
        _log.warning(
            "api.monitoring_alerts.not_audited", extra={"error.type": type(error).__name__}
        )
        try:
            await centre.withdraw(silence_id)
        except ConnectionError:
            _log.error("api.monitoring_alerts.not_withdrawn")
        return False
    return True


def build_router(centre: AlertCentre | None) -> APIRouter:
    router = APIRouter()

    @router.get(ALERTS_PATH, operation_id="listAlerts", response_model=AlertsView)
    async def list_alerts(request: Request) -> AlertsView | JSONResponse:
        who = await require_permission(request, Permission.VIEW_DASHBOARDS)
        if isinstance(who, JSONResponse):
            return who
        if centre is None:
            return _unavailable("The alert servers are not set up on this machine.")
        try:
            return alerts_view(await centre.state(), datetime.now(UTC))
        except ConnectionError:
            _log.warning("api.monitoring_alerts.unavailable")
            return _unavailable("The alert servers do not answer. Alerts may be going unseen.")

    @router.post(
        ACKNOWLEDGE_PATH, operation_id="acknowledgeAlert", response_model=AlertAcknowledged
    )
    async def acknowledge_alert(
        alertId: str,
        request: Request,
    ) -> AlertAcknowledged | JSONResponse:
        who = await require_permission(request, Permission.MANAGE_PLATFORM)
        if isinstance(who, JSONResponse):
            return who
        services = cast("ChatServices | None", request.app.state.chat)
        if centre is None or services is None or services.audit is None:
            return _unavailable("Alerts cannot be acknowledged: no alert server or no audit log.")
        try:
            done = await centre.acknowledge(alertId)
        except ConnectionError:
            _log.warning("api.monitoring_alerts.unavailable")
            return _unavailable("The alert servers do not answer.")
        if done is None:
            return problem_response(
                status_code=404,
                title="No such alert",
                code="alert_not_found",
                detail="This alert is not firing any more.",
            )
        if not done.created:  # someone else's acknowledgement: nothing new to audit or undo
            message = "Already acknowledged"
        elif not await _audited(centre, services.audit, done.silence_id, AuditEvent(
            org_id=who.org_id,
            action="alert.acknowledged",
            object_type="pulse.alert",
            object_id=alertId,
            outcome="success",
            actor_kind="user",
            actor_hmac=services.actor_hmac(who),
            details={"silence_id": done.silence_id},
        )):  # fmt: skip
            return _unavailable("The audit log cannot be written, so nothing was acknowledged.")
        else:
            hours = int(ACKNOWLEDGED_FOR.total_seconds() // 3600)
            message = f"Acknowledged. No reminders for {hours} hours"
        return AlertAcknowledged(ok=True, message=message, id=alertId)

    return router
