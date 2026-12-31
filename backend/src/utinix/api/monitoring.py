"""Monitoring & audit > Audit log and Traces: the audit trail, its SIEM status, its export, and
the steps behind one answer.

Reads go through Vault's `AuditReader`, a login in `utinix_auditor` on `utinix_audit`: read
only, limited by RLS to the caller's organisation, and separate from the writer. Only roles that
allow view-audit-log may call these routes (auditors, security admins); platform admins may not
(separation of duties, ADR 0011 decision 13).

Who acted is stored only as a keyed hash of the staff record's id. The label is worked out here:
the server hashes the ids of the organisation's people (kept for five minutes) and matches. No
hash-to-person table is stored, and no hash is sent to the browser.

Owner: Pulse (Indra).
"""

from __future__ import annotations

import base64
import csv
import io
import json
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Final, cast
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from utinix.api.auth import require_permission
from utinix.api.problems import problem_response
from utinix.api.wiring import ChatServices
from utinix.keystone import Permission, Principal
from utinix.vault.ports import (
    AuditEvent,
    AuditQuery,
    AuditReader,
    AuditRecord,
    ModelCallRow,
    ShieldDecisionRow,
    SiemState,
    TraceStore,
)

router = APIRouter()
_log = logging.getLogger("utinix.pulse.audit_log")

IST: Final = timezone(timedelta(hours=5, minutes=30), "IST")
DAYS: Final = frozenset({7, 30, 180})
EXPORT_ROWS: Final = 50_000
NAMES_TTL_SECONDS: Final = 300.0
SIEM_FRESH: Final = timedelta(minutes=15)
_FORMULA_START: Final = ("=", "+", "-", "@", "\t", "\r")


class _BadRequestError(Exception):
    pass


def _unavailable() -> JSONResponse:
    return problem_response(
        status_code=503,
        title="The audit log is not available",
        code="audit_unavailable",
        detail="The audit store is not configured or not reachable.",
    )


def _bad(detail: str) -> JSONResponse:
    return problem_response(
        status_code=400, title="Invalid request", code="invalid_request", detail=detail
    )


def _services(request: Request) -> ChatServices | None:
    return getattr(request.app.state, "chat", None)


# ---------------------------------------------------------------------------- parameters


@dataclass(frozen=True, slots=True)
class _Filter:
    text: str | None
    days: int


def _text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        raise _BadRequestError("q must be 1 to 80 characters.")
    return value.strip()


def _days(value: object) -> int:
    if value is None:
        return 7
    try:
        days = int(cast(str, value))
    except (TypeError, ValueError):
        raise _BadRequestError("days must be 7, 30 or 180.") from None
    if isinstance(value, bool) or days not in DAYS:
        raise _BadRequestError("days must be 7, 30 or 180.")
    return days


def _int(value: str | None, name: str, low: int, high: int, default: int) -> int:
    if value is None:
        return default
    if not value.isdecimal() or not low <= int(value) <= high:
        raise _BadRequestError(f"{name} must be a whole number from {low} to {high}.")
    return int(value)


# ---------------------------------------------------------------------------- actor labels


async def _names(request: Request, services: ChatServices, org_id: UUID) -> Mapping[str, str]:
    """actor_hmac -> display name for the org's people, cached for five minutes."""
    cache: dict[UUID, tuple[float, dict[str, str]]] = request.app.state.__dict__.setdefault(
        "audit_actor_names", {}
    )
    now = time.monotonic()
    hit = cache.get(org_id)
    if hit is not None and hit[0] > now:
        return hit[1]
    names: dict[str, str] = {}
    if services.staff is not None:
        for person in await services.staff.names(org_id):
            names[services.actor_hmac_for(person.user_id)] = person.display_name
    cache[org_id] = (now + NAMES_TTL_SECONDS, names)
    return names


def _label(record: AuditRecord, names: Mapping[str, str], me: tuple[str, str]) -> str:
    if record.actor_kind == "system":
        return "System"
    if record.actor_kind == "service":
        return "Service"
    if record.actor_hmac is None:
        return "Unknown user"
    if record.actor_hmac == me[0]:
        return me[1]
    return names.get(record.actor_hmac, "Unknown user")


def _me(services: ChatServices, who: Principal) -> tuple[str, str]:
    return services.actor_hmac(who), who.display_name or "You"


def _target(record: AuditRecord) -> str:
    return f"{record.object_type} {record.object_id}" if record.object_id else record.object_type


def _ip(record: AuditRecord) -> str:
    value = record.details.get("ip")
    return value if isinstance(value, str) and value else "—"


def _row(record: AuditRecord, label: str) -> dict[str, object]:
    local = record.at.astimezone(IST)
    row: dict[str, object] = {
        "id": str(record.seq),
        "time": f"{local:%b} {local.day} {local:%H:%M}",
        "at": record.at.astimezone(UTC).isoformat(),
        "actor": label,
        "actorKind": record.actor_kind,
        "event": record.action,
        "outcome": record.outcome,
        "target": _target(record),
        "ip": _ip(record),
    }
    if record.request_id is not None:
        row["requestId"] = str(record.request_id)
    return row


async def _query(
    request: Request,
    services: ChatServices,
    who: Principal,
    flt: _Filter,
    span: tuple[int, int | None],
) -> tuple[AuditQuery, Mapping[str, str]]:
    """The reader's query for this filter; `span` is (limit, before_seq)."""
    limit, before = span
    names = await _names(request, services, who.org_id)
    actors: frozenset[str] = frozenset()
    if flt.text is not None:
        needle = flt.text.lower()
        mine = _me(services, who)
        everyone = {**names, mine[0]: mine[1]}
        actors = frozenset(h for h, name in everyone.items() if needle in name.lower())
    query = AuditQuery(
        org_id=who.org_id,
        since=datetime.now(UTC) - timedelta(days=flt.days),
        limit=limit,
        before_seq=before,
        text=flt.text,
        actors=actors,
    )
    return query, names


# ---------------------------------------------------------------------------- routes


async def _reader_for(
    request: Request,
) -> tuple[Principal, ChatServices, AuditReader] | JSONResponse:
    who = await require_permission(request, Permission.VIEW_AUDIT_LOG)
    if isinstance(who, JSONResponse):
        return who
    services = _services(request)
    if services is None or services.audit_reader is None:
        return _unavailable()
    return who, services, services.audit_reader


@router.get("/admin/v1/monitoring/audit", operation_id="listAuditEvents")
async def list_audit_events(request: Request) -> Response:
    allowed = await _reader_for(request)
    if isinstance(allowed, JSONResponse):
        return allowed
    who, services, reader = allowed
    params = request.query_params
    try:
        flt = _Filter(_text(params.get("q")), _days(params.get("days")))
        limit = _int(params.get("limit"), "limit", 1, 200, 50)
        cursor = params.get("cursor")
        before = None if cursor is None else _int(cursor, "cursor", 1, 2**63 - 1, 0)
    except _BadRequestError as error:
        return _bad(str(error))
    try:
        query, names = await _query(request, services, who, flt, (limit, before))
        page = await reader.page(query)
    except (ConnectionError, OSError) as error:
        _log.warning("pulse.audit_log.unavailable", extra={"error.type": type(error).__name__})
        return _unavailable()
    me = _me(services, who)
    body: dict[str, object] = {
        "items": [_row(r, _label(r, names, me)) for r in page.records],
        "total": page.total,
        "totalCapped": page.total_capped,
    }
    if len(page.records) == limit and page.records[-1].seq > 1:
        body["nextCursor"] = str(page.records[-1].seq)
    _log.info("pulse.audit_log.read", extra={"utinix.items": len(page.records)})
    return Response(json.dumps(body), media_type="application/json",
                    headers={"Cache-Control": "no-store"})  # fmt: skip


def _siem_body(state: SiemState, now: datetime) -> dict[str, object]:
    fresh = state.sent_at is not None and now - state.sent_at <= SIEM_FRESH
    if state.head == 0:
        ok, message = True, "No audit events yet."
    elif state.behind == 0 and state.sent_at is None:
        # Retention removed every event before the SIEM was set up: none waits, none was sent.
        ok, message = True, "No audit events are waiting for the SIEM. Nothing has been sent yet."
    elif state.behind == 0 and state.sent_at is not None:
        ok = True
        last = f"{state.sent_at.astimezone(IST):%d %b %H:%M} IST"
        message = f"The SIEM has every audit event. Last sent {last}."
    elif fresh:
        ok, message = True, f"Sending: {state.behind} events on their way to the SIEM."
    else:
        ok = False
        since = (
            f" Last sent {state.sent_at.astimezone(IST):%d %b %H:%M} IST."
            if state.sent_at is not None
            else " Nothing has been sent yet."
        )
        reason = f" Last error: {state.last_error_code}." if state.last_error_code else ""
        message = f"{state.behind} events are waiting for the SIEM.{since}{reason}"
    body: dict[str, object] = {"ok": ok, "message": message, "behind": state.behind}
    if state.sent_at is not None:
        body["lastSentAt"] = state.sent_at.astimezone(UTC).isoformat()
    if state.last_error_code:
        body["lastError"] = state.last_error_code
    return body


@router.post("/admin/v1/monitoring/audit/actions/siem-status", operation_id="getSiemStatus")
async def get_siem_status(request: Request) -> Response:
    allowed = await _reader_for(request)
    if isinstance(allowed, JSONResponse):
        return allowed
    who, _, reader = allowed
    try:
        state = await reader.siem_state(who.org_id)
    except (ConnectionError, OSError) as error:
        _log.warning("pulse.audit_log.unavailable", extra={"error.type": type(error).__name__})
        return _unavailable()
    return JSONResponse(_siem_body(state, datetime.now(UTC)),
                        headers={"Cache-Control": "no-store"})  # fmt: skip


def _cell(value: str) -> str:
    """A spreadsheet runs a cell that starts with = + - @ as a formula: make it plain text."""
    return f"'{value}" if value.startswith(_FORMULA_START) else value


def _csv(records: Sequence[AuditRecord], labels: Sequence[str]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["seq", "time_ist", "actor", "actor_kind", "event", "outcome", "target",
                     "ip", "request_id", "hash"])  # fmt: skip
    for record, label in zip(records, labels, strict=True):
        writer.writerow(
            _cell(v)
            for v in (
                str(record.seq),
                record.at.astimezone(IST).isoformat(timespec="seconds"),
                label,
                record.actor_kind,
                record.action,
                record.outcome,
                _target(record),
                _ip(record),
                str(record.request_id or ""),
                record.hash,
            )
        )
    return out.getvalue()


async def _export_filter(request: Request) -> _Filter:
    raw = await request.body()
    if not raw.strip():
        return _Filter(None, 7)
    try:
        body = json.loads(raw)
    except ValueError:
        raise _BadRequestError("The body must be JSON.") from None
    if not isinstance(body, dict) or set(cast(dict[str, object], body)) - {"q", "days"}:
        raise _BadRequestError("The body may carry only q and days.")
    fields = cast(dict[str, object], body)
    return _Filter(_text(fields.get("q")), _days(fields.get("days")))


@router.post("/admin/v1/monitoring/audit/actions/export", operation_id="exportAuditEvents")
async def export_audit_events(request: Request) -> Response:
    allowed = await _reader_for(request)
    if isinstance(allowed, JSONResponse):
        return allowed
    who, services, reader = allowed
    try:
        flt = await _export_filter(request)
    except _BadRequestError as error:
        return _bad(str(error))
    if services.audit is None:
        return _unavailable()  # an export that cannot be audited is not made (I-11)
    try:
        query, names = await _query(request, services, who, flt, (EXPORT_ROWS, None))
        page = await reader.page(query)
        me = _me(services, who)
        labels = [_label(r, names, me) for r in page.records]
        await services.audit.record(
            AuditEvent(
                org_id=who.org_id,
                action="audit.export",
                object_type="audit.log",
                outcome="success",
                actor_kind="user",
                actor_hmac=me[0],
                details={"days": flt.days, "rows": len(page.records),
                         "searched": flt.text is not None},
            )
        )  # fmt: skip
    except (ConnectionError, OSError) as error:
        _log.warning("pulse.audit_log.unavailable", extra={"error.type": type(error).__name__})
        return _unavailable()
    stamp = datetime.now(IST).strftime("%Y%m%d-%H%M")
    _log.info("pulse.audit_log.exported", extra={"utinix.items": len(page.records)})
    return Response(
        _csv(page.records, labels),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="utinix-audit-{stamp}.csv"',
            "Cache-Control": "no-store",
        },
    )


# ---------------------------------------------------------------------------------- traces

TRACE_SLACK: Final = timedelta(seconds=2)
TRACE_OPEN: Final = timedelta(minutes=10)  # how far an unfinished answer is searched
_ENDS: Final = {"chat.answer.answered": "answered", "chat.answer.refused": "refused"}
_MIN_WIDTH: Final = 0.6


def _conduit_hmac(actor_hmac: str) -> str | None:
    """Conduit's request log keeps the same HMAC as hex; the audit trail as base64url."""
    try:
        return base64.urlsafe_b64decode(actor_hmac + "=" * (-len(actor_hmac) % 4)).hex()
    except ValueError:
        return None


def _ms(delta: timedelta) -> int:
    return max(0, round(delta.total_seconds() * 1000))


@dataclass(frozen=True, slots=True)
class _Step:
    label: str
    note: str
    at: datetime
    ms: int


def _audit_step(record: AuditRecord) -> _Step:
    d = record.details
    if record.action == "chat.answer.started":
        return _Step("Weave", "Request received", record.at, 0)
    if record.action == "chat.answer.answered":
        quotes, tokens = d.get("quote_count"), d.get("output_tokens")
        return _Step("Weave", f"Answered · {quotes} quotes · {tokens} tokens", record.at, 0)
    if record.action == "chat.answer.refused":
        return _Step("Weave", f"Refused · {d.get('refusal_type')}", record.at, 0)
    return _Step("Audit", f"{record.action} · {record.outcome}", record.at, 0)


def _call_step(call: ModelCallRow) -> _Step:
    model = call.model or "no model"
    first = f" · first token {call.first_token_ms} ms" if call.first_token_ms is not None else ""
    note = f"{model} · {call.prompt_tokens}+{call.completion_tokens} tokens · {call.outcome}{first}"
    return _Step(f"Conduit · {call.alias}", note, call.started_at, call.latency_ms)


def _shield_step(decision: ShieldDecisionRow) -> _Step:
    note = f"{decision.rule}: {decision.action} ({decision.mode})"
    return _Step(f"Shield ({decision.stage})", note, decision.at, 0)


def _spans(steps: Sequence[_Step], start: datetime, total_ms: int) -> list[dict[str, object]]:
    scale = 100 / max(total_ms, 1)
    spans: list[dict[str, object]] = []
    for step in sorted(steps, key=lambda s: s.at):
        offset = min(100.0, _ms(step.at - start) * scale)
        width = max(_MIN_WIDTH, step.ms * scale)
        spans.append({
            "label": step.label,
            "note": step.note,
            "duration": f"{step.ms} ms",
            "start": round(offset, 2),
            "width": round(min(width, 100.0 - offset), 2),
        })  # fmt: skip
    return spans


async def _trace_request_id(request: Request) -> UUID:
    try:
        body = json.loads(await request.body() or b"null")
    except ValueError:
        raise _BadRequestError("The body must be JSON.") from None
    if not isinstance(body, dict) or set(cast(dict[str, object], body)) != {"requestId"}:
        raise _BadRequestError("The body must carry only requestId.")
    value = cast(dict[str, object], body)["requestId"]
    try:
        if not isinstance(value, str):
            raise ValueError(value)
        return UUID(value)
    except ValueError:
        raise _BadRequestError("requestId must be a UUID.") from None


def _chat_message_id(events: Sequence[AuditRecord]) -> UUID | None:
    """The chat message the events are about. Conduit records it on each model call (#560) and
    Shield as its request id (#545), so both are found by it, not by the HTTP request id the
    audit rows carry."""
    for event in events:
        if event.object_type == "chat.message" and event.object_id:
            try:
                return UUID(event.object_id)
            except ValueError:
                continue
    return None


async def _model_calls(
    store: TraceStore,
    who: Principal,
    events: Sequence[AuditRecord],
    message: UUID | None,
    end: datetime | None,
) -> tuple[Sequence[ModelCallRow], str | None]:
    """The request's model calls, and a note when they are missing or not matched exactly."""
    if not who.roles & {"platform_admin", "budget_owner", "auditor"}:
        return [], "Your role cannot see Conduit's request log, so model calls are hidden."
    if message is not None:
        calls = await store.calls_for_message(who.org_id, who.roles, message)
        if calls:
            return calls, None
    # Calls logged before migration 0023 name no message: match the person and the time.
    start, actor = events[0].at, events[0].actor_hmac
    hexed = _conduit_hmac(actor) if actor else None
    if hexed is not None:
        window_end = (end or start + TRACE_OPEN) + TRACE_SLACK
        calls = await store.model_calls(
            who.org_id, who.roles, hexed, start - TRACE_SLACK, window_end
        )
        if calls:
            return calls, (
                "Model calls are matched by the same person and this answer's time window: they "
                "carry no message id, so a call from another chat at the same moment can appear."
            )
    return [], "No model calls are recorded for this request."


async def _related(
    services: ChatServices, who: Principal, events: Sequence[AuditRecord]
) -> tuple[list[_Step], list[str], datetime | None]:
    """Model calls and Shield decisions for the request, and notes on what was left out."""
    notes: list[str] = []
    steps: list[_Step] = []
    end = next((e.at for e in events if e.action in _ENDS), None)
    store = services.traces
    if store is None:
        notes.append("Model calls and Shield decisions are not available on this server.")
        return steps, notes, end
    message = _chat_message_id(events)
    calls, note = await _model_calls(store, who, events, message, end)
    steps += [_call_step(c) for c in calls]
    if note is not None:
        notes.append(note)
    decisions: Sequence[ShieldDecisionRow] = []
    if message is not None:
        decisions = await store.shield_decisions(who.org_id, who.roles, message)
    steps += [_shield_step(d) for d in decisions]
    if not decisions:
        notes.append("No Shield decisions are recorded for this request.")
    return steps, notes, end


def _status(final: AuditRecord | None, first: AuditRecord, notes: list[str]) -> str:
    if final is not None:
        return _ENDS[final.action]
    if datetime.now(UTC) - first.at < TRACE_OPEN:
        return "in_progress"
    # Weave audits started, answered and refused; an answer that errored leaves no outcome.
    notes.append("No answer or refusal was recorded for this request; it may have failed.")
    return "unfinished"


@router.post("/admin/v1/monitoring/traces/actions/find", operation_id="findTrace")
async def find_trace(request: Request) -> Response:
    gate = await _reader_for(request)
    if isinstance(gate, JSONResponse):
        return gate
    who, services, reader = gate
    try:
        request_id = await _trace_request_id(request)
    except _BadRequestError as error:
        return _bad(str(error))
    try:
        events = await reader.for_request(who.org_id, request_id)
        if not events:
            return problem_response(
                status_code=404, title="No such trace", code="trace_not_found",
                detail="No audit events for this request in your organisation.",
            )  # fmt: skip
        steps, notes, end = await _related(services, who, events)
        names = await _names(request, services, who.org_id)
    except (ConnectionError, OSError) as error:
        _log.warning("pulse.trace.unavailable", extra={"error.type": type(error).__name__})
        return _unavailable()
    first = events[0]
    finish = max([end or first.at, *(s.at + timedelta(milliseconds=s.ms) for s in steps)])
    total = _ms(finish - first.at)
    local = first.at.astimezone(IST)
    final = next((e for e in events if e.action in _ENDS), None)
    body: dict[str, object] = {
        "requestId": str(request_id),
        "status": _status(final, first, notes),
        "startedAt": first.at.astimezone(UTC).isoformat(),
        "time": f"{local:%b} {local.day}, {local:%H:%M:%S}",
        "actor": _label(first, names, _me(services, who)),
        "spans": _spans([*(_audit_step(e) for e in events), *steps], first.at, total),
        "notes": notes,
    }
    if final is not None:
        body["durationMs"] = total
    _log.info("pulse.trace.found", extra={"utinix.items": len(steps) + len(events)})
    # It names a colleague: never keep it in a shared workstation's browser cache.
    return JSONResponse(body, headers={"Cache-Control": "no-store"})
