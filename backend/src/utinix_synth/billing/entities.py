"""Records with a lifecycle: their state at any instant comes from fixed transition times.

``row(at)`` gives the row as the replica shows it at ``at``; ``times()`` lists every instant at
which the row changes, so the live feed knows which rows to rewrite in a window.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

Row = tuple[object, ...]


class Lifecycle(Protocol):
    @property
    def created(self) -> datetime: ...

    def times(self) -> tuple[datetime, ...]: ...

    def row(self, at: datetime) -> Row: ...


def _if(when: datetime | None, at: datetime) -> datetime | None:
    return when if when is not None and when <= at else None


def _day(when: datetime | None, at: datetime) -> date | None:
    shown = _if(when, at)
    return None if shown is None else shown.date()


def changed_in(entity: Lifecycle, since: datetime, until: datetime) -> bool:
    return entity.created < until and any(since <= t < until for t in entity.times())


@dataclass(frozen=True, slots=True)
class Application:
    """A new LT connection: applied, (estimate issued and paid if the line needs extending),
    released. ``due_by`` is the supply-code deadline; ``released`` after it is a breach."""

    number: str
    consumer_number: str
    applicant_name: str
    category: str
    load_kw: float
    section: str
    division: str
    applied_at: datetime
    needs_extension: bool
    estimate_issued_at: datetime | None
    estimate_paid_at: datetime | None
    due_by: date
    released_at: datetime

    @property
    def created(self) -> datetime:
        return self.applied_at

    def times(self) -> tuple[datetime, ...]:
        steps = (self.applied_at, self.estimate_issued_at, self.estimate_paid_at, self.released_at)
        return tuple(t for t in steps if t is not None)

    def status(self, at: datetime) -> str:
        if self.released_at <= at:
            return "released"
        if _if(self.estimate_paid_at, at):
            return "estimate_paid"
        if _if(self.estimate_issued_at, at):
            return "estimate_issued"
        return "applied"

    def row(self, at: datetime) -> Row:
        released = self.released_at <= at
        due_known = not self.needs_extension or _if(self.estimate_paid_at, at) is not None
        return (
            self.number, self.applicant_name, self.category, self.load_kw, self.section,
            self.division, self.applied_at, self.needs_extension,
            _day(self.estimate_issued_at, at), _day(self.estimate_paid_at, at),
            self.due_by if due_known else None,
            self.released_at.date() if released else None,
            self.consumer_number if released else None, self.status(at),
        )  # fmt: skip


@dataclass(frozen=True, slots=True)
class Notice:
    """A disconnection notice for arrears above three months of current charges."""

    number: str
    consumer_number: str
    consumption_month: date
    bill_number: str
    issued_at: datetime
    amount_due: int
    avg_current: int
    expires_on: date
    expired_at: datetime  # the first instant after the expiry date
    settled_at: datetime | None  # paid in full within the notice period

    @property
    def created(self) -> datetime:
        return self.issued_at

    def times(self) -> tuple[datetime, ...]:
        return (self.issued_at, self.settled_at or self.expired_at)

    def row(self, at: datetime) -> Row:
        settled = _if(self.settled_at, at)
        status = "settled" if settled else "expired_unpaid" if self.expired_at <= at else "issued"
        return (
            self.number, self.consumer_number, self.consumption_month, self.bill_number,
            self.issued_at, self.amount_due, self.avg_current, self.expires_on, status, settled,
        )  # fmt: skip


@dataclass(frozen=True, slots=True)
class VigilanceCase:
    """Theft detected at inspection: provisional assessment, objection window, final order."""

    number: str
    consumer_number: str
    division: str
    inspected_at: datetime
    tamper_from: date
    tamper_months: int
    unrecorded_kwh: int
    assessed_energy_charge: int
    assessment: int
    served_at: datetime
    objection_deadline: date
    objection_filed_at: datetime | None
    final_at: datetime

    @property
    def created(self) -> datetime:
        return self.inspected_at

    def times(self) -> tuple[datetime, ...]:
        steps = (self.inspected_at, self.served_at, self.objection_filed_at, self.final_at)
        return tuple(t for t in steps if t is not None)

    def row(self, at: datetime) -> Row:
        status = (
            "final_assessment" if self.final_at <= at
            else "provisional_assessment" if self.served_at <= at
            else "inspected"
        )  # fmt: skip
        served = self.served_at <= at
        return (
            self.number, self.consumer_number, self.division, self.inspected_at,
            self.tamper_from, self.tamper_months, self.unrecorded_kwh,
            self.assessed_energy_charge, self.assessment if served else None,
            _day(self.served_at, at), self.objection_deadline if served else None,
            _day(self.objection_filed_at, at), _day(self.final_at, at), status,
        )  # fmt: skip


@dataclass(frozen=True, slots=True)
class Complaint:
    number: str
    consumer_number: str | None
    application_number: str | None
    kind: str
    channel: str
    language: str
    description: str
    division: str
    section: str
    registered_at: datetime
    assigned_to: str
    assigned_at: datetime
    in_progress_at: datetime
    resolved_at: datetime
    closed_at: datetime

    @property
    def created(self) -> datetime:
        return self.registered_at

    def times(self) -> tuple[datetime, ...]:
        return (
            self.registered_at, self.assigned_at, self.in_progress_at, self.resolved_at,
            self.closed_at,
        )  # fmt: skip

    def status(self, at: datetime) -> str:
        if self.closed_at <= at:
            return "closed"
        if self.resolved_at <= at:
            return "resolved"
        if self.in_progress_at <= at:
            return "in_progress"
        return "assigned" if self.assigned_at <= at else "registered"

    def row(self, at: datetime) -> Row:
        assigned = self.assigned_at <= at
        return (
            self.number, self.consumer_number, self.application_number, self.kind,
            self.channel, self.language, self.description, self.division, self.section,
            self.status(at), self.registered_at, self.assigned_to if assigned else None,
            _if(self.assigned_at, at), _if(self.in_progress_at, at), _if(self.resolved_at, at),
            _if(self.closed_at, at),
        )  # fmt: skip


@dataclass(frozen=True, slots=True)
class WorkNote:
    at: datetime
    author: str
    note: str


@dataclass(frozen=True, slots=True)
class Incident:
    number: str
    title: str
    description: str
    category: str
    priority: str
    raised_by: str
    raised_from: str  # office code: HQ, a division, sub-division or section
    assignee: str
    created_at: datetime
    assigned_at: datetime
    in_progress_at: datetime
    awaiting_approval_at: datetime | None
    approval_from: str | None
    approved_at: datetime | None
    resolved_at: datetime
    closed_at: datetime
    notes: tuple[WorkNote, ...]

    @property
    def created(self) -> datetime:
        return self.created_at

    def times(self) -> tuple[datetime, ...]:
        steps = (
            self.created_at, self.assigned_at, self.in_progress_at, self.awaiting_approval_at,
            self.approved_at, self.resolved_at, self.closed_at,
        )  # fmt: skip
        return tuple(t for t in steps if t is not None)

    def status(self, at: datetime) -> str:
        if self.closed_at <= at:
            return "closed"
        if self.resolved_at <= at:
            return "resolved"
        waiting = _if(self.awaiting_approval_at, at)
        if waiting and not _if(self.approved_at, at):
            return "awaiting_approval"
        if self.in_progress_at <= at:
            return "in_progress"
        return "assigned" if self.assigned_at <= at else "new"

    def row(self, at: datetime) -> Row:
        resolved = self.resolved_at <= at
        resolution = self.notes[-1].note if resolved and self.notes else None
        return (
            self.number, self.title, self.description, self.category, self.priority,
            self.raised_by, self.raised_from, self.assignee if self.assigned_at <= at else None,
            self.status(at), self.created_at, _if(self.assigned_at, at),
            _if(self.in_progress_at, at), _if(self.awaiting_approval_at, at),
            self.approval_from if _if(self.awaiting_approval_at, at) else None,
            _if(self.approved_at, at), _if(self.resolved_at, at), _if(self.closed_at, at),
            resolution,
        )  # fmt: skip

    def note_rows(self) -> list[tuple[datetime, Row]]:
        return [
            (n.at, (self.number, k, n.at, n.author, n.note))
            for k, n in enumerate(self.notes, start=1)
        ]
