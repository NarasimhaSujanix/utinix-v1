"""TrueRead rows from the world: pure functions, no database, no wall clock.

Every reading comes straight from ``world.history(consumer)``; this module only adds what TrueRead
itself knows (which OCR model ran, whether QC looked at it, when the route's cycle closed).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import NamedTuple
from uuid import UUID

from utinix_synth.world import World, facts
from utinix_synth.world.config import IST
from utinix_synth.world.consumers import Consumer, Route
from utinix_synth.world.history import (
    OCR_DIP_MONTH,
    READING_STATUS_TEXT,
    ConsumerMonth,
    add_months,
)
from utinix_synth.world.staff import Employee

# Facts local to TrueRead (not shared with other writers, so they live here, not in facts.py).

OCR_MODEL_AFTER_FROM = OCR_DIP_MONTH  # v3.2 rolled out on 1 July 2026, the dip month
DIVISION_CENTRE: dict[str, tuple[float, float]] = {  # town centres, for synthetic meter GPS
    "D1": (20.4625, 85.8830),  # Cuttack
    "D2": (20.2961, 85.8245),  # Bhubaneswar
    "D3": (20.6505, 85.5981),  # Dhenkanal
    "D4": (19.8135, 85.8312),  # Puri
}
SECTION_SPREAD_DEG = 0.08  # a section's centre lies within this of its division's town
METER_SPREAD_DEG = 0.012  # a meter lies within this of its section's centre
LEGACY_MODEL = "SB-200"
LEGACY_FIRMWARE = "4.8.2"
LEGACY_SPARES = 6
NEW_MODEL = "MS-HH400"
NEW_FIRMWARE = "1.3.0"
NEW_BATCH_SIZE = 50  # facts.PO_DELIVERED_BY_NOW arrive in batches of this size
PHOTO_UNREADABLE_SHARE = 0.15  # of OCR misreads below PHOTO_UNREADABLE_BELOW confidence
PHOTO_UNREADABLE_BELOW = 0.60
REVIEW_LAG_DOUBTFUL_H = (2.0, 30.0)  # hours from queueing to review
REVIEW_LAG_SAMPLE_H = (6.0, 72.0)
MAX_REVIEW_LAG = timedelta(hours=72)
NOT_STARTED_GRACE = timedelta(hours=12)  # a cycle not started this long after schedule is late
CYCLE_CLOSE = time(18, 0)  # walks end by 17:00; a cycle closes at 18:00 on its last day

STATUSES = ("planned", "in_progress", "completed", "behind_schedule")
OUTCOMES = ("ocr_correct", "reader_correct", "both_wrong", "photo_unreadable")
REASONS = ("low_confidence", "entry_mismatch", "low_confidence_and_mismatch", "qc_sample")


def ocr_model_for(day: date) -> str:
    """The OCR model the handhelds ran on ``day``."""
    if day >= facts.OCR_MODEL_FIX_DATE:
        return facts.OCR_MODEL_FIX
    if day >= OCR_MODEL_AFTER_FROM:
        return facts.OCR_MODEL_AFTER
    return facts.OCR_MODEL_BEFORE


def at_midnight(d: date) -> datetime:
    return datetime.combine(d, time(0, 0), IST)


# ------------------------------------------------------------------ people and devices


class ReaderRow(NamedTuple):
    user_id: UUID
    employee_code: str
    name: str
    role: str  # reader | supervisor
    division: str | None
    office: str
    status: str  # active | disabled
    handheld_serial: str | None


class HandheldRow(NamedTuple):
    serial: str
    vendor: str | None
    model: str
    firmware: str
    ocr_model_version: str
    po_no: str | None
    delivered_on: date
    status: str  # issued | in_store | returned
    assigned_reader: str | None
    assigned_on: date | None


def mr_staff(world: World) -> list[Employee]:
    """Meter readers and meter-reading supervisors, in roster order."""
    return [e for e in world.staff if e.designation in ("Meter Reader", "Meter Reading Supervisor")]


def supervisors(world: World) -> list[Employee]:
    return [e for e in world.staff if e.designation == "Meter Reading Supervisor"]


def handheld_batches(world: World) -> list[tuple[date, int]]:
    """Delivery dates and sizes of the new handhelds: after the PO, before ``world.now``."""
    total = facts.PO_DELIVERED_BY_NOW
    count = -(-total // NEW_BATCH_SIZE)
    span = (world.now.date() - facts.PO_DATE).days
    rng = world.rng("trueread", "handheld-batches")
    out: list[tuple[date, int]] = []
    for k in range(count):
        day = facts.PO_DATE + timedelta(days=(k + 1) * span // (count + 1) + rng.randint(-3, 3))
        out.append((day, min(NEW_BATCH_SIZE, total - k * NEW_BATCH_SIZE)))
    return out


def handhelds_and_readers(
    world: World, until: datetime
) -> tuple[list[HandheldRow], list[ReaderRow]]:
    """The device fleet and the TrueRead users as of ``until``.

    Every meter-reading staff member had an old handheld; when the first batch of new ones
    arrives, active staff get a new one and hand the old one back.
    """
    staff = mr_staff(world)
    active = [e for e in staff if e.status == "active"]
    now_ocr = ocr_model_for(until.date())
    legacy_day = date(2019, 4, 1)
    holder: dict[str, str] = {}
    devices: list[HandheldRow] = []
    batches = [(d, n) for d, n in handheld_batches(world) if at_midnight(d) < until]
    issue_day = batches[0][0] if batches else None
    new_serials: list[tuple[str, date]] = []
    for d, n in batches:
        base = len(new_serials)
        new_serials.extend((f"MSH26-{base + i + 1:05d}", d) for i in range(n))
    issued: dict[str, str] = {}  # employee code -> new serial
    if issue_day is not None:
        for e, (serial, _) in zip(active, new_serials, strict=False):
            issued[e.code] = serial
    for i, e in enumerate([*staff, *[None] * LEGACY_SPARES], start=1):
        serial = f"SB19-{i:04d}"
        code = e.code if e is not None else None
        returned = code is None or code in issued or (e is not None and e.status != "active")
        status = (
            "returned"
            if code is not None and returned
            else "in_store"
            if code is None
            else "issued"
        )
        devices.append(
            HandheldRow(serial, None, LEGACY_MODEL, LEGACY_FIRMWARE, now_ocr, None, legacy_day,
                        status, None if returned else code, None if returned else legacy_day)
        )  # fmt: skip
        if code is not None and not returned:
            holder[code] = serial
    by_serial = {s: c for c, s in issued.items()}
    for serial, d in new_serials:
        code = by_serial.get(serial)
        devices.append(
            HandheldRow(serial, facts.AWARDED_VENDOR, NEW_MODEL, NEW_FIRMWARE, now_ocr, facts.PO_NO,
                        d, "issued" if code else "in_store", code, d if code else None)
        )  # fmt: skip
        if code is not None:
            holder[code] = serial
    readers = [
        ReaderRow(
            world.config.uid("trueread-user", e.code),
            e.code,
            e.display_name,
            "supervisor" if e.designation == "Meter Reading Supervisor" else "reader",
            e.division,
            e.office,
            "active" if e.status == "active" else "disabled",
            holder.get(e.code),
        )
        for e in staff
    ]
    return devices, readers


# ------------------------------------------------------------------ routes and meters


class RouteRow(NamedTuple):
    code: str
    section: str
    division: str
    reader_code: str
    reading_day: int
    size: int


class MeterRow(NamedTuple):
    serial: str
    consumer_number: str
    route_code: str
    seq: int
    meter_type: str
    latitude: float
    longitude: float
    installed_on: date


def route_rows(world: World) -> list[RouteRow]:
    return [
        RouteRow(r.code, r.section, r.division, r.reader, r.reading_day, r.size)
        for r in world.routes
    ]


def routed(world: World) -> list[Consumer]:
    """Consumers TrueRead reads by hand (smart meters and HT are read remotely)."""
    return [c for c in world.consumers if c.route is not None]


def _section_centre(world: World, section: str, division: str) -> tuple[float, float]:
    lat, lon = DIVISION_CENTRE[division]
    rng = world.rng("trueread", "section-centre", section)
    return (
        lat + rng.uniform(-SECTION_SPREAD_DEG, SECTION_SPREAD_DEG),
        lon + rng.uniform(-SECTION_SPREAD_DEG, SECTION_SPREAD_DEG),
    )


def meter_rows(world: World, consumers: Iterable[Consumer]) -> Iterable[MeterRow]:
    centres: dict[str, tuple[float, float]] = {}
    for c in consumers:
        if c.route is None:
            continue
        if c.section not in centres:
            centres[c.section] = _section_centre(world, c.section, c.division)
        lat, lon = centres[c.section]
        rng = world.rng("trueread", "gps", c.meter_serial)
        yield MeterRow(
            c.meter_serial, c.number, c.route, c.route_seq, c.meter_type,
            round(lat + rng.uniform(-METER_SPREAD_DEG, METER_SPREAD_DEG), 6),
            round(lon + rng.uniform(-METER_SPREAD_DEG, METER_SPREAD_DEG), 6),
            c.connected,
        )  # fmt: skip


# ------------------------------------------------------------------ cycles


@dataclass(frozen=True, slots=True)
class CyclePlan:
    cycle_id: UUID
    route: str
    m: int  # month index of the consumption month in the world's history
    reading_month: date
    consumption_month: date
    opens_at: datetime  # the cycle exists from the start of its reading month
    scheduled: datetime  # the same instant as every history Reading.scheduled on the route
    planned_finish: datetime  # end of the walk with no delay
    closes_at: datetime  # end of the actual walk (route delay included); NR recorded here


def cycle_plans(world: World, route: Route) -> list[CyclePlan]:
    first = world.month_starts[0]
    spread = (route.size * 3) // 300  # the history's walk: about three days per 300 meters
    out: list[CyclePlan] = []
    for m in range(world.config.months):
        reading_month = add_months(first, m + 1)
        scheduled = datetime.combine(reading_month.replace(day=route.reading_day), time(9, 0), IST)
        planned = datetime.combine(scheduled.date() + timedelta(days=spread), CYCLE_CLOSE, IST)
        out.append(
            CyclePlan(
                world.config.uid("trueread-cycle", f"{route.code}:{reading_month:%Y-%m}"),
                route.code, m, reading_month, add_months(first, m), at_midnight(reading_month),
                scheduled, planned, planned + timedelta(days=world.route_delay(route.code, m)),
            )
        )  # fmt: skip
    return out


class CycleRow(NamedTuple):
    cycle_id: UUID
    route_code: str
    reading_month: date
    consumption_month: date
    scheduled_start: datetime
    planned_finish: datetime
    actual_start: datetime | None
    actual_finish: datetime | None
    status: str
    days_behind: int
    meters_planned: int


def cycle_state(
    plan: CyclePlan, first: datetime | None, last: datetime | None, until: datetime
) -> tuple[str, datetime | None, datetime | None, int]:
    """(status, actual start, actual finish, days behind) as of ``until``.

    ``first`` and ``last`` are the earliest and latest reading times loaded so far.
    """
    started = first if first is not None and first < until else None
    if until >= plan.closes_at:
        return "completed", started, last, 0
    if started is None:
        if until <= plan.scheduled + NOT_STARTED_GRACE:
            return "planned", None, None, 0
        return "behind_schedule", None, None, max(1, (until.date() - plan.scheduled.date()).days)
    late_start = (started.date() - plan.scheduled.date()).days
    overrun = (until.date() - plan.planned_finish.date()).days
    if late_start >= 1 or until > plan.planned_finish:
        return "behind_schedule", started, None, max(1, late_start, overrun)
    return "in_progress", started, None, 0


def cycle_row(
    plan: CyclePlan,
    first: datetime | None,
    last: datetime | None,
    until: datetime,
    meters_planned: int,
) -> CycleRow:
    status, start, finish, behind = cycle_state(plan, first, last, until)
    return CycleRow(
        plan.cycle_id, plan.route, plan.reading_month, plan.consumption_month, plan.scheduled,
        plan.planned_finish, start, finish, status, behind, meters_planned,
    )  # fmt: skip


def meters_planned(consumers: Sequence[Consumer], reading_month: date) -> int:
    """Meters on a route with a reading due: connected before the reading month starts."""
    return sum(1 for c in consumers if c.connected < reading_month)


# ------------------------------------------------------------------ readings and reviews


class ReadingRow(NamedTuple):
    reading_id: UUID
    meter_serial: str
    consumer_number: str
    route_code: str
    cycle_id: UUID
    reading_month: date
    consumption_month: date
    reader_code: str
    scheduled_at: datetime
    taken_at: datetime | None
    recorded_at: datetime  # taken, or the cycle's close for NR
    status: str
    status_text: str
    register_prev: int
    register_curr: int | None
    reader_entry: int | None
    ocr_value: int | None
    ocr_confidence: float | None
    ocr_model: str | None
    photo_key: str | None
    accepted_value: int | None
    consumption: int | None
    needs_review: bool


class ReviewRow(NamedTuple):
    review_id: UUID
    reading_id: UUID
    reason: str
    queued_at: datetime
    status: str  # pending | done
    reviewer_code: str | None
    reviewed_at: datetime | None
    outcome: str | None


def review_reason(r: ReadingRow) -> str | None:
    """Why a reading goes to the review queue without sampling, or None."""
    if r.status != "OK" or r.ocr_confidence is None:
        return None
    low = r.ocr_confidence < facts.OCR_REVIEW_BELOW_CONFIDENCE
    mismatch = r.reader_entry != r.ocr_value
    if low and mismatch:
        return "low_confidence_and_mismatch"
    return "low_confidence" if low else "entry_mismatch" if mismatch else None


def review_outcome(r: ReadingRow, unreadable_roll: float) -> str:
    """Judged against the accepted value."""
    ocr_wrong = r.ocr_value != r.accepted_value
    conf = r.ocr_confidence if r.ocr_confidence is not None else 1.0
    if ocr_wrong and conf < PHOTO_UNREADABLE_BELOW and unreadable_roll < PHOTO_UNREADABLE_SHARE:
        return "photo_unreadable"
    if not ocr_wrong:
        return "ocr_correct"
    return "reader_correct" if r.reader_entry == r.accepted_value else "both_wrong"


class Reviewers:
    """Picks a supervisor who was on the roll on the review date, preferring the division."""

    def __init__(self, staff: Sequence[Employee]) -> None:
        self._staff = sorted(staff, key=lambda e: e.code)

    def _on_roll(self, e: Employee, day: date) -> bool:
        return e.status != "suspended" and e.joined <= day and (e.left is None or day < e.left)

    def pick(self, division: str, day: date, roll: float) -> str:
        local = [e for e in self._staff if e.division == division and self._on_roll(e, day)]
        pool = local or [e for e in self._staff if self._on_roll(e, day)] or self._staff
        return pool[int(roll * len(pool)) % len(pool)].code


def consumer_rows(  # noqa: PLR0913 - one meter's whole TrueRead story
    world: World,
    c: Consumer,
    history: Sequence[ConsumerMonth],
    *,
    plans: Sequence[CyclePlan],
    reader_code: str,
    reviewers: Reviewers,
) -> tuple[list[ReadingRow], list[ReviewRow]]:
    """Every reading (and every review) this route meter will ever have, with event times.

    ``plans`` are the cycles of the consumer's route indexed by month index. Callers filter by
    ``recorded_at`` / ``queued_at`` / ``reviewed_at`` against their window.
    """
    if c.route is None:
        return [], []
    rng = world.rng("trueread", "qc", c.index)
    readings: list[ReadingRow] = []
    reviews: list[ReviewRow] = []
    for cm in history:
        sample_roll, unreadable_roll, lag_roll, pick_roll = (rng.random() for _ in range(4))
        rd = cm.reading
        plan = plans[cm.index]
        ok = rd.status == "OK"
        curr = rd.register_curr if ok else None
        row = ReadingRow(
            reading_id=world.config.uid(
                "trueread-reading", f"{c.meter_serial}:{plan.reading_month}"
            ),
            meter_serial=c.meter_serial,
            consumer_number=c.number,
            route_code=c.route,
            cycle_id=plan.cycle_id,
            reading_month=plan.reading_month,
            consumption_month=cm.month,
            reader_code=rd.reader or reader_code,
            scheduled_at=rd.scheduled,
            taken_at=rd.taken,
            recorded_at=rd.taken or plan.closes_at,
            status=rd.status,
            status_text=READING_STATUS_TEXT[rd.status],
            register_prev=rd.register_prev,
            register_curr=rd.register_curr,
            reader_entry=rd.reader_entry,
            ocr_value=rd.ocr_value,
            ocr_confidence=rd.ocr_confidence,
            ocr_model=ocr_model_for(rd.taken.date())
            if rd.ocr_value is not None and rd.taken is not None
            else None,
            photo_key=rd.photo_key,
            accepted_value=curr,
            consumption=curr - rd.register_prev if curr is not None else None,
            needs_review=False,
        )
        reason = review_reason(row)
        if reason is None and ok and sample_roll < facts.QC_SAMPLE_PCT / 100:
            reason = "qc_sample"
        if reason is not None:
            row = row._replace(needs_review=reason != "qc_sample")
            lo, hi = REVIEW_LAG_SAMPLE_H if reason == "qc_sample" else REVIEW_LAG_DOUBTFUL_H
            reviewed = row.recorded_at + timedelta(minutes=round((lo + lag_roll * (hi - lo)) * 60))
            reviews.append(
                ReviewRow(
                    world.config.uid("trueread-review", row.reading_id), row.reading_id, reason,
                    row.recorded_at, "done",
                    reviewers.pick(c.division, reviewed.astimezone(IST).date(), pick_roll),
                    reviewed, review_outcome(row, unreadable_roll),
                )
            )  # fmt: skip
        readings.append(row)
    return readings, reviews


def review_as_of(r: ReviewRow, until: datetime) -> ReviewRow:
    """The queue entry as the database holds it at ``until``: pending until reviewed."""
    if r.reviewed_at is not None and r.reviewed_at < until:
        return r
    return r._replace(status="pending", reviewer_code=None, reviewed_at=None, outcome=None)


def route_index(world: World) -> dict[str, list[Consumer]]:
    by_route: dict[str, list[Consumer]] = {}
    for c in routed(world):
        if c.route is not None:
            by_route.setdefault(c.route, []).append(c)
    return by_route
