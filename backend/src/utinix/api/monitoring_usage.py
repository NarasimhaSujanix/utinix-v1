"""Monitoring & audit > Usage & adoption and Staff feedback (AD-MO-01, #324).

`contracts/openapi/admin.yaml` is the source of truth; a contract test asserts these models match.

- `GET /admin/v1/monitoring/usage`: counts only, for every role with view-dashboards.
  Vault adds up departments where fewer than 5 people asked.
- `GET /admin/v1/monitoring/feedback`: thumbs-down to review, with the comment as it was masked
  when given (I-6). It needs edit-assistants, and Vault then shows an assistant's owner only
  that assistant's feedback (I-5).
- `POST /admin/v1/monitoring/feedback/{feedbackId}/actions`: close a review.

Usage reads a whole period of questions, so an answer is kept for five minutes per organisation
and period. Comments and names are never logged (I-1).

Owner: Pulse (Indra).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Final, Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from utinix.api.auth import require_permission
from utinix.api.problems import problem_response
from utinix.keystone import Permission, Principal
from utinix.vault.ports import (
    Caller,
    FeedbackReview,
    FeedbackTotals,
    MonitoringStore,
    UsageGroup,
    UsageTotals,
)

_log = logging.getLogger("utinix.api.monitoring_usage")

USAGE_PATH: Final = "/admin/v1/monitoring/usage"
FEEDBACK_PATH: Final = "/admin/v1/monitoring/feedback"
ACTION_PATH: Final = "/admin/v1/monitoring/feedback/{feedbackId}/actions"
IST: Final = timezone(timedelta(hours=5, minutes=30), "IST")
CACHE_SECONDS: Final = 300.0
NO_STORE: Final = {"Cache-Control": "no-store"}  # names a colleague: not in a shared browser

Period = Literal["Last 30 days", "Last 7 days", "This quarter"]
PERIODS: Final[tuple[Period, ...]] = ("Last 30 days", "Last 7 days", "This quarter")
_PERIOD: Final[dict[str, Period]] = {p: p for p in PERIODS}
Tone = Literal["ok", "warn", "err", "pri", "sec", "mut"]
_LAKH: Final = 100_000


class MonitoringStat(BaseModel):
    label: str
    value: str
    tone: Tone
    icon: str


class UsageSeries(BaseModel):
    labels: list[str]
    values: list[int]
    unit: str


class UsageBar(BaseModel):
    label: str
    value: str
    pct: float


class AssistantUsage(BaseModel):
    id: str
    name: str
    questions: int
    users: int
    helpful: int | None
    trend: int | None


class UsageView(BaseModel):
    stats: list[MonitoringStat]
    days: UsageSeries
    departments: list[UsageBar]
    offices: list[UsageBar]
    assistants: list[AssistantUsage]


class FeedbackItem(BaseModel):
    id: str
    assistant: str
    comment: str
    reason: str
    sender: str = Field(serialization_alias="from")  # `from` is a Python keyword
    when: str
    status: Literal["Open", "Closed"]


class FeedbackView(BaseModel):
    stats: list[MonitoringStat]
    items: list[FeedbackItem]


class FeedbackAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["close"]


class FeedbackActionResult(BaseModel):
    ok: bool
    message: str
    id: str


# ---- numbers as the console shows them --------------------------------------------------------


def indian(n: int) -> str:
    """12,34,567; from one lakh up, 12.3 lakh."""
    if n >= _LAKH:
        return f"{n / _LAKH:.1f} lakh"
    return str(n) if n < 1000 else f"{n // 1000},{n % 1000:03d}"  # below a lakh both styles agree


def _pct(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def _shown(pct: int | None) -> str:
    return "—" if pct is None else f"{pct}%"


def window(period: Period, now: datetime) -> tuple[datetime, datetime]:
    """Whole days in India time up to now: today is the last of the 7 or 30."""
    today = now.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "This quarter":
        start = today.replace(month=3 * ((today.month - 1) // 3) + 1, day=1)
    else:
        start = today - timedelta(days=6 if period == "Last 7 days" else 29)
    return start, now


def _days(groups: Sequence[UsageGroup], since: datetime, until: datetime) -> UsageSeries:
    """One value per day, days without a question included."""
    found = {g.key: g.questions for g in groups}
    first, last = since.astimezone(IST).date(), until.astimezone(IST).date()
    days: list[date] = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    return UsageSeries(
        labels=[f"{d.day} {d:%b}" for d in days],
        values=[found.get(d.isoformat(), 0) for d in days],
        unit="questions",
    )


def _trend(now: int, before: int) -> int | None:
    return round(100 * (now - before) / before) if before else None


@dataclass(frozen=True, slots=True)
class UsageRead:
    """What one page reads: this period, and the assistants of the same length before it."""

    since: datetime
    until: datetime
    totals: UsageTotals
    days: Sequence[UsageGroup]
    departments: Sequence[UsageGroup]
    assistants: Sequence[UsageGroup]
    before: Sequence[UsageGroup]


def usage_view(period: Period, read: UsageRead) -> UsageView:
    asked, earlier = period.lower(), {g.key: g.questions for g in read.before}
    helpful = _pct(read.totals.up, read.totals.up + read.totals.down)
    weekly = _pct(read.totals.weekly_people, read.totals.staff)
    top = max((g.questions for g in read.departments), default=0) or 1
    return UsageView(
        stats=[
            MonitoringStat(label=f"Active staff ({asked})", value=indian(read.totals.people),
                           tone="pri", icon="users"),
            MonitoringStat(label=f"Questions ({asked})", value=indian(read.totals.questions),
                           tone="sec", icon="chat"),
            MonitoringStat(label="Weekly active of those with access", value=_shown(weekly),
                           tone="ok", icon="act"),
            MonitoringStat(label="Answers rated helpful", value=_shown(helpful),
                           tone="warn", icon="tup"),
        ],
        days=_days(read.days, read.since, read.until),
        departments=[
            UsageBar(label=g.name or "No department", value=indian(g.questions),
                     pct=round(100 * g.questions / top, 1))
            for g in read.departments if g.questions
        ],
        offices=[],  # the directory holds no office yet
        assistants=[
            AssistantUsage(id=g.key or "general", name=g.name or "General chat",
                           questions=g.questions, users=g.people,
                           helpful=_pct(g.up, g.up + g.down),
                           trend=_trend(g.questions, earlier.get(g.key, 0)))
            for g in read.assistants if g.questions
        ],
    )  # fmt: skip


def _ago(then: datetime, now: datetime) -> str:
    minutes = max(0, int((now - then).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes}m ago"
    if minutes < 24 * 60:
        return f"{minutes // 60}h ago"
    local = then.astimezone(IST)
    return f"{local.day} {local:%b}"


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    return f"{seconds / 3600:.1f} hours" if seconds < 86400 else f"{seconds / 86400:.1f} days"


def _item(r: FeedbackReview, now: datetime) -> FeedbackItem:
    return FeedbackItem(
        id=str(r.message_id),
        assistant=r.assistant or "General chat",
        comment=r.comment or "",
        reason="No reason given" if r.reason is None else r.reason.replace("_", " ").capitalize(),
        sender=r.person or "Unknown user",
        when=_ago(r.created_at, now),
        status="Open" if r.closed_at is None else "Closed",
    )


def feedback_view(
    totals: FeedbackTotals, reviews: Sequence[FeedbackReview], now: datetime
) -> FeedbackView:
    rated = totals.up + totals.down
    return FeedbackView(
        stats=[
            MonitoringStat(label="Helpful", value=_shown(_pct(totals.up, rated)),
                           tone="ok", icon="tup"),
            MonitoringStat(label="Ratings this month", value=indian(rated), tone="sec", icon="cmt"),
            MonitoringStat(label="Open for review", value=indian(totals.open),
                           tone="warn", icon="alert"),
            MonitoringStat(label="Median time to close",
                           value=_duration(totals.median_close_seconds), tone="pri", icon="clock"),
        ],
        items=[_item(r, now) for r in reviews],
    )  # fmt: skip


# ---- routes ---------------------------------------------------------------------------------


def _caller(who: Principal) -> Caller:
    """The verified caller as Vault takes it (I-2), as in `collections_admin._caller`."""
    try:
        user = uuid.UUID(who.user_id)
    except ValueError:
        user = uuid.uuid5(who.org_id, who.user_id)
    return Caller(org_id=who.org_id, user_id=user, roles=who.roles)


def _unavailable() -> JSONResponse:
    return problem_response(
        status_code=503,
        title="Monitoring data unavailable",
        code="monitoring_unavailable",
        detail="Usage and feedback cannot be read or changed now. Try again later.",
    )


def _bad(detail: str) -> JSONResponse:
    return problem_response(
        status_code=400, title="Invalid request", code="invalid_request", detail=detail
    )


class _UsageCache:
    """Views for five minutes per organisation and period; one reader fills each entry."""

    def __init__(self) -> None:
        self._views: dict[tuple[uuid.UUID, Period], tuple[float, UsageView]] = {}
        self._filling: dict[tuple[uuid.UUID, Period], asyncio.Lock] = {}

    async def get(self, store: MonitoringStore, caller: Caller, period: Period) -> UsageView:
        key = (caller.org_id, period)
        async with self._filling.setdefault(key, asyncio.Lock()):
            hit = self._views.get(key)
            if hit is not None and hit[0] > time.monotonic():
                return hit[1]
            view = await _read_usage(store, caller, period)
            self._views[key] = (time.monotonic() + CACHE_SECONDS, view)
            return view


async def _read_usage(store: MonitoringStore, caller: Caller, period: Period) -> UsageView:
    since, until = window(period, datetime.now(UTC))
    totals, days, departments, assistants, before = await asyncio.gather(
        store.usage(caller, since, until),
        store.usage_by(caller, since, until, "day"),
        store.usage_by(caller, since, until, "department"),
        store.usage_by(caller, since, until, "assistant"),
        store.usage_by(caller, since - (until - since), since, "assistant"),
    )
    read = UsageRead(since, until, totals, days, departments, assistants, before)
    return usage_view(period, read)


def build_router(store: MonitoringStore | None) -> APIRouter:
    router = APIRouter()
    cache = _UsageCache()

    @router.get(USAGE_PATH, operation_id="getMonitoringUsage", response_model=UsageView)
    async def get_usage(request: Request) -> UsageView | JSONResponse:
        who = await require_permission(request, Permission.VIEW_DASHBOARDS)
        if isinstance(who, JSONResponse):
            return who
        asked = request.query_params.get("period", PERIODS[0])
        period = _PERIOD.get(asked)
        if period is None:
            return _bad(f"period must be one of: {', '.join(PERIODS)}.")
        if store is None:
            return _unavailable()
        try:
            return await cache.get(store, _caller(who), period)
        except ConnectionError:
            _log.warning("api.monitoring_usage.unavailable")
            return _unavailable()

    @router.get(FEEDBACK_PATH, operation_id="listFeedback", response_model=FeedbackView)
    async def list_feedback(request: Request, response: Response) -> FeedbackView | JSONResponse:
        who = await require_permission(request, Permission.EDIT_ASSISTANTS)
        if isinstance(who, JSONResponse):
            return who
        if store is None:
            return _unavailable()
        now = datetime.now(UTC)
        month = now.astimezone(IST).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        try:
            totals, reviews = await store.feedback(_caller(who), month)
        except ConnectionError:
            _log.warning("api.monitoring_usage.unavailable")
            return _unavailable()
        response.headers.update(NO_STORE)
        return feedback_view(totals, reviews, now)

    @router.post(ACTION_PATH, operation_id="actOnFeedback", response_model=FeedbackActionResult)
    async def act_on_feedback(
        feedbackId: str,
        request: Request,
    ) -> FeedbackActionResult | JSONResponse:
        who = await require_permission(request, Permission.EDIT_ASSISTANTS)
        if isinstance(who, JSONResponse):
            return who
        try:
            message_id = uuid.UUID(feedbackId)
            FeedbackAction.model_validate_json(await request.body())
        except (ValueError, ValidationError):
            return _bad('The id must be a UUID and the body {"action": "close"}.')
        if store is None:
            return _unavailable()
        try:
            closed = await store.close_feedback(_caller(who), message_id)
        except ConnectionError:
            _log.warning("api.monitoring_usage.unavailable")
            return _unavailable()
        if not closed:
            return problem_response(
                status_code=404,
                title="No such feedback",
                code="feedback_not_found",
                detail="There is no feedback to review with this id, or it is not yours to close.",
            )
        return FeedbackActionResult(ok=True, message="Review closed", id=str(message_id))

    return router
