"""Rows for every billing table, derived from the world.

Two kinds of source:
- ``scan`` walks ``world.histories()`` once (the expensive part) and yields bills and payments as
  it goes, while summing feeder energy and deriving disconnection notices and vigilance cases;
- everything else (network, tariffs, consumers, applications, complaints, tickets, procurement)
  needs only the world itself and a ``world.rng("billing", ...)`` stream.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache

from utinix_synth.billing import texts
from utinix_synth.billing.entities import (
    Application,
    Complaint,
    Incident,
    Notice,
    Row,
    VigilanceCase,
    WorkNote,
)
from utinix_synth.billing.rules import at, end_of, feeder_close, input_kwh
from utinix_synth.trueread.rows import at_midnight, handheld_batches
from utinix_synth.world import World, facts, ids
from utinix_synth.world.config import IST
from utinix_synth.world.consumers import Consumer
from utinix_synth.world.geography import CIRCLE
from utinix_synth.world.history import ConsumerMonth, add_months
from utinix_synth.world.staff import Employee
from utinix_synth.world.tariff import CATEGORIES, ORDERS, charges, energy_charge, order_for

Timed = tuple[datetime, Row]

# Local facts of the billing replica (not shared with other writers).
ITSM_GO_LIVE = date(2026, 4, 1)  # the service desk tool started numbering incidents here
EX12_CREATED = datetime(2026, 12, 1, 10, 40, tzinfo=IST)
EX38_CREATED = datetime(2026, 12, 14, 11, 5, tzinfo=IST)
COMPLAINT_RATE = 0.012  # complaints per live consumer per month, before seasonality
METER_MAKES = ("Secure Meters", "L&T", "Genus", "HPL", "Landis+Gyr")


def live_from(c: Consumer) -> datetime:
    """When a consumer appears in billing: the release of the connection, 11:00 IST."""
    return at(c.connected, 11)


# ---------------------------------------------------------------- network and tariffs


def network_rows(world: World) -> dict[str, list[Row]]:
    net = world.network
    sub_div = {s.code: s.division for s in net.subdivisions}
    return {
        "network.circle": [CIRCLE],
        "network.divisions": [
            (d.code, CIRCLE[0], d.name, d.town, d.pin, ",".join(d.languages)) for d in net.divisions
        ],
        "network.subdivisions": [(s.code, s.division, s.name) for s in net.subdivisions],
        "network.sections": [
            (s.code, s.subdivision, sub_div[s.subdivision], s.name, s.pin) for s in net.sections
        ],
        "network.feeders": [
            (f.code, f.section, f.division, f.name, f.kind, 11, f.technical_loss)
            for f in net.feeders
        ],
        "network.dtrs": [(t.code, t.feeder, t.kva) for t in net.dtrs],
    }


def tariff_rows() -> dict[str, list[Row]]:
    rates: list[Row] = []
    slabs: list[Row] = []
    rents: list[Row] = []
    for o in ORDERS:
        for cat, rate in o.rates.items():
            rates.append(
                (o.code, cat, rate.fixed_paise_per_kw, rate.duty_pct, rate.kj_monthly_paise)
            )
            floor = 0
            for k, s in enumerate(rate.slabs, start=1):
                slabs.append((o.code, cat, k, floor, s.up_to_kwh, s.paise_per_kwh))
                floor = s.up_to_kwh or floor
        rents.extend((o.code, meter, paise) for meter, paise in o.meter_rent_paise.items())
    return {
        "billing.tariff_categories": list(CATEGORIES.items()),
        "billing.tariff_orders": [
            (
                o.code,
                o.title,
                o.effective_from,
                o.due_days,
                o.prompt_rebate_pct,
                o.dps_pct_per_month,
            )
            for o in ORDERS
        ],
        "billing.tariff_rates": rates,
        "billing.tariff_slabs": slabs,
        "billing.meter_rents": rents,
    }


# ---------------------------------------------------------------- consumers


def consumer_row(world: World, c: Consumer) -> Row:
    sub = c.section[:4]
    return (
        c.number, world.config.uid("consumer", c.number), c.name, c.address, c.mobile, c.email,
        c.aadhaar_ref, c.category, c.load_kw, c.connected, c.division, sub, c.section, c.feeder,
        c.dtr, c.route, c.language, "live", live_from(c),
    )  # fmt: skip


def meter_row(c: Consumer) -> Row:
    make = METER_MAKES[c.index % len(METER_MAKES)]
    phase = 3 if c.load_kw > 5 or c.category in ("LTI", "HT", "IRR") else 1
    return (c.meter_serial, c.number, c.meter_type, make, phase, c.connected)


def expected_monthly_bill(c: Consumer) -> int:
    return charges(
        order_for(c.connected), c.category, round(c.base_kwh), c.load_kw, c.meter_type
    ).total


def deposit_row(c: Consumer) -> Row:
    expected = expected_monthly_bill(c)
    amount = round(expected * facts.SECURITY_DEPOSIT_MONTHS / 100) * 100  # whole rupees
    return (f"SD{c.index:07d}", c.number, c.connected, expected,
            facts.SECURITY_DEPOSIT_MONTHS, amount)  # fmt: skip


def consumer_events(world: World) -> list[tuple[datetime, str, Row]]:
    """(time, table, row) for consumers, meters and deposits, all at the connection release."""
    out: list[tuple[datetime, str, Row]] = []
    for c in world.consumers:
        t = live_from(c)
        out.append((t, "billing.consumers", consumer_row(world, c)))
        out.append((t, "billing.meters", meter_row(c)))
        out.append((t, "billing.security_deposits", deposit_row(c)))
    return out


@cache
def applications(world: World) -> tuple[Application, ...]:
    """New connections released inside the window, with the supply-code timeline.

    No extension: released within NEW_CONNECTION_DAYS_NO_EXTENSION of the application. With an
    extension: within NEW_CONNECTION_DAYS_WITH_EXTENSION of paying the estimate. A few breach.
    """
    first = world.month_starts[0]
    out: list[Application] = []
    for c in world.consumers:
        if c.connected < first:
            continue
        r = world.rng("billing", "new-connection", c.index)
        extension = r.random() < 0.3
        issued: datetime | None = None
        paid: datetime | None = None
        if extension:
            if r.random() < 0.1:  # breach: released more than 30 days after the estimate
                gap = r.randint(33, 40)
                paid_after = r.randint(1, gap - facts.NEW_CONNECTION_DAYS_WITH_EXTENSION - 1)
            else:
                gap = r.randint(12, 40)
                paid_after = r.randint(
                    max(1, gap - facts.NEW_CONNECTION_DAYS_WITH_EXTENSION), min(gap - 2, 12)
                )
            applied = c.connected - timedelta(days=gap)
            issued = at(applied + timedelta(days=min(paid_after, r.randint(1, 3))), 9)
            paid = at(applied + timedelta(days=paid_after), 13)
            due = paid.date() + timedelta(days=facts.NEW_CONNECTION_DAYS_WITH_EXTENSION)
        else:
            breach = r.random() < 0.08
            gap = (
                r.randint(8, 20) if breach else r.randint(5, facts.NEW_CONNECTION_DAYS_NO_EXTENSION)
            )
            applied = c.connected - timedelta(days=gap)
            due = applied + timedelta(days=facts.NEW_CONNECTION_DAYS_NO_EXTENSION)
        out.append(
            Application(
                number=f"NC/{c.division}/{applied:%Y}/{c.index:07d}", consumer_number=c.number,
                applicant_name=c.name, category=c.category, load_kw=c.load_kw, section=c.section,
                division=c.division, applied_at=at(applied, r.randint(10, 16), r.randint(0, 59)),
                needs_extension=extension, estimate_issued_at=issued, estimate_paid_at=paid,
                due_by=due, released_at=live_from(c),
            )
        )  # fmt: skip
    return tuple(out)


# ---------------------------------------------------------------- the history scan


def bill_row(c: Consumer, cm: ConsumerMonth) -> Row:
    b, r = cm.bill, cm.reading
    return (
        c.number, cm.month, b.number, b.bill_date, b.due_date, b.tariff, b.basis, r.status,
        r.register_prev, r.register_curr, b.billed_kwh, b.energy, b.fixed, b.duty,
        b.meter_rent, b.arrears, b.dps, b.rebate, b.payable,
    )  # fmt: skip


def payment_rows(c: Consumer, cm: ConsumerMonth) -> Iterator[Timed]:
    for p in cm.payments:
        yield p.paid_at, (p.receipt, c.number, cm.month, cm.bill.number, p.paid_at, p.amount,
                          p.mode)  # fmt: skip


def notices_for(c: Consumer, months: list[ConsumerMonth]) -> list[Notice]:
    """A notice when a bill's arrears exceed three months of average current charges and the
    overdue amount is still unpaid two days after the due date. One open notice at a time."""
    payments = sorted((p for cm in months for p in cm.payments), key=lambda p: p.paid_at)
    currents: list[int] = []
    out: list[Notice] = []
    next_allowed = date.min
    for cm in months:
        b = cm.bill
        recent = currents[-6:]
        if len(recent) >= 3 and b.bill_date.date() >= next_allowed:
            avg = sum(recent) // len(recent)
            if b.arrears > facts.DISCONNECTION_ARREARS_MONTHS * avg:
                paid_by_due = sum(p.amount for p in cm.payments if p.paid_at.date() <= b.due_date)
                overdue = b.arrears + b.dps - paid_by_due
                if overdue > 0:
                    issued = at(b.due_date + timedelta(days=2), 11)
                    expires = issued.date() + timedelta(days=facts.DISCONNECTION_NOTICE_DAYS)
                    expired_at = end_of(expires)
                    settled: datetime | None = None
                    paid = 0
                    for p in payments:
                        if issued <= p.paid_at < expired_at:
                            paid += p.amount
                            if paid >= overdue:
                                settled = p.paid_at
                                break
                    out.append(
                        Notice(f"DN/{c.division}/{issued:%Y%m}/{c.index:07d}", c.number,
                               cm.month, b.number, issued, overdue, avg, expires, expired_at,
                               settled)
                    )  # fmt: skip
                    next_allowed = expires + timedelta(days=60)
        currents.append(b.current)
    return out


def vigilance_for(world: World, c: Consumer, months: list[ConsumerMonth]) -> VigilanceCase | None:
    """Tampering found a few months after it starts; assessed per the supply code."""
    if c.theft_from is None:
        return None
    r = world.rng("billing", "vigilance", c.index)
    detect = c.theft_from + r.randint(2, 5)
    month = add_months(world.month_starts[0], detect)
    inspected = at(month.replace(day=r.randint(3, 26)), r.randint(10, 16), r.randint(0, 59))
    tampered = [cm for cm in months if c.theft_from <= cm.index < detect]
    tampered = tampered[-facts.THEFT_ASSESSMENT_MAX_MONTHS :]
    unrecorded = sum(cm.true_kwh - cm.recorded_kwh for cm in tampered)
    charge = sum(
        energy_charge(order_for(cm.month), c.category, cm.true_kwh)
        - energy_charge(order_for(cm.month), c.category, cm.recorded_kwh)
        for cm in tampered
    )
    served = at(inspected.date() + timedelta(days=1), 12)
    deadline = served.date() + timedelta(days=facts.THEFT_OBJECTION_DAYS)
    objection = (
        at(served.date() + timedelta(days=r.randint(2, facts.THEFT_OBJECTION_DAYS)), 14)
        if r.random() < 0.4
        else None
    )
    final = at(deadline + timedelta(days=r.randint(5, 25)), 16)
    return VigilanceCase(
        number=f"VIG/{c.division}/{inspected:%Y}/{c.index:07d}", consumer_number=c.number,
        division=c.division, inspected_at=inspected,
        tamper_from=add_months(world.month_starts[0], c.theft_from),
        tamper_months=len(tampered), unrecorded_kwh=unrecorded, assessed_energy_charge=charge,
        assessment=facts.THEFT_ASSESSMENT_MULTIPLE * charge, served_at=served,
        objection_deadline=deadline, objection_filed_at=objection, final_at=final,
    )  # fmt: skip


@dataclass(slots=True)
class Scan:
    """What one pass over the histories leaves behind besides the rows it streamed."""

    cutoff: datetime
    later_bills: list[Timed] = field(default_factory=list[Timed])
    later_payments: list[Timed] = field(default_factory=list[Timed])
    feeder: dict[tuple[str, date], list[int]] = field(
        default_factory=dict[tuple[str, date], list[int]]
    )
    notices: list[Notice] = field(default_factory=list[Notice])
    cases: list[VigilanceCase] = field(default_factory=list[VigilanceCase])

    def feeder_rows(self, world: World) -> list[Timed]:
        feeders = {f.code: f for f in world.network.feeders}
        out: list[Timed] = []
        for (code, month), (true, billed, amount, collected) in sorted(self.feeder.items()):
            f = feeders[code]
            close = feeder_close(month)
            energy = input_kwh(true, f.technical_loss, f.theft_loss)
            out.append((close, (code, month, energy, billed, amount, collected, close)))
        return out


Sink = Callable[[Row], None]


def _account(
    feeder: dict[tuple[str, date], list[int]],
    code: str,
    cm: ConsumerMonth,
    close: datetime,
    cycle: dict[tuple[int, int], date],
) -> None:
    """Add one LT consumer-month to its feeder's energy account (true kWh, billed kWh, billed
    amount) and its receipts to the account of the cycle they fall in (cash basis)."""
    acc = feeder.setdefault((code, cm.month), [0, 0, 0, 0])
    acc[0] += cm.true_kwh
    b = cm.bill
    if b.bill_date < close:
        acc[1] += b.billed_kwh
        acc[2] += b.payable - b.arrears
    for p in cm.payments:
        month = cycle.get((p.paid_at.year, p.paid_at.month))
        if month is not None:
            feeder.setdefault((code, month), [0, 0, 0, 0])[3] += p.amount


def scan(world: World, cutoff: datetime, on_bill: Sink | None, on_payment: Sink | None) -> Scan:
    """Walk every history once. Bills and payments before ``cutoff`` go to the sinks (or are
    dropped when a sink is None); later ones are kept on the returned ``Scan``."""
    out = Scan(cutoff)
    closes = {m: feeder_close(m) for m in world.month_starts}
    # Receipts in calendar month M+1 (the billing cycle of consumption month M) count for M.
    cycle = {(add_months(m, 1).year, add_months(m, 1).month): m for m in world.month_starts}
    for c, months in world.histories():
        for cm in months:
            b = cm.bill
            row = bill_row(c, cm)
            if b.bill_date < cutoff:
                if on_bill is not None:
                    on_bill(row)
            else:
                out.later_bills.append((b.bill_date, row))
            for when, prow in payment_rows(c, cm):
                if when < cutoff:
                    if on_payment is not None:
                        on_payment(prow)
                else:
                    out.later_payments.append((when, prow))
            if c.category != "HT":  # HT supply is metered and accounted at its own point
                _account(out.feeder, c.feeder, cm, closes[cm.month], cycle)
        out.notices.extend(notices_for(c, months))
        case = vigilance_for(world, c, months)
        if case is not None:
            out.cases.append(case)
    return out


# ---------------------------------------------------------------- staff pools


def _active(e: Employee, day: date) -> bool:
    return e.status != "suspended" and e.joined <= day and (e.left is None or e.left > day)


def _pick(r: random.Random, pool: list[Employee], fallback: list[Employee], day: date) -> str:
    live = [e for e in pool if _active(e, day)] or [e for e in fallback if _active(e, day)]
    return r.choice(live or fallback).code


@dataclass(frozen=True, slots=True)
class _Pools:
    field_by_div: dict[str, list[Employee]]
    care_by_div: dict[str, list[Employee]]
    vig_by_div: dict[str, list[Employee]]
    field_all: list[Employee]
    care_all: list[Employee]
    vig_all: list[Employee]


def _pools(world: World) -> _Pools:
    def by_div(people: list[Employee]) -> dict[str, list[Employee]]:
        out: dict[str, list[Employee]] = {}
        for e in people:
            out.setdefault(e.division or "HQ", []).append(e)
        return out

    field_staff = [
        e for e in world.staff
        if e.department == "OM" and e.designation in ("Junior Engineer", "Lineman")
    ]  # fmt: skip
    care = [e for e in world.staff if e.designation == "Customer Care Executive"]
    vig = [e for e in world.staff if e.department == "VIG"]
    return _Pools(by_div(field_staff), by_div(care), by_div(vig), field_staff, care, vig)


# ---------------------------------------------------------------- complaints

_MONTH_FACTOR = (0.85, 0.85, 0.9, 1.0, 1.3, 1.3, 1.25, 1.2, 1.15, 1.0, 0.85, 0.85)
_TYPE_WEIGHT = {
    "no_supply": 28, "low_voltage": 12, "bill_dispute": 20, "meter_fault": 10,
    "new_connection_delay": 4, "streetlight": 9, "theft_report": 3, "transformer_fault": 6,
}  # fmt: skip
_RESOLVE_HOURS = {
    "no_supply": (1.5, 10), "low_voltage": (12, 96), "bill_dispute": (48, 360),
    "meter_fault": (48, 240), "new_connection_delay": (72, 480), "streetlight": (24, 120),
    "theft_report": (72, 720), "transformer_fault": (6, 48),
}  # fmt: skip
_CHANNELS = ("call_centre", "web", "whatsapp", "walk_in", "app")
_CHANNEL_WEIGHT = (40, 12, 22, 14, 12)


def type_weights(month: int) -> list[float]:
    """Seasonal mix: no-supply peaks in summer (Apr-Jun) and the monsoon (Jul-Sep)."""
    out: list[float] = []
    for kind in texts.COMPLAINT_TYPES:
        w = float(_TYPE_WEIGHT[kind])
        if kind == "no_supply":
            w *= {4: 1.3, 5: 2.0, 6: 2.0, 7: 1.8, 8: 1.8, 9: 1.8}.get(month, 1.0)
        elif (kind == "low_voltage" and month in (4, 5, 6)) or (
            kind == "transformer_fault" and 5 <= month <= 9
        ):
            w *= 1.6
        out.append(w)
    return out


def complaint_text(r: random.Random, kind: str, language: str, pii: tuple[str, str] | None) -> str:
    lang = texts.complaint_language(language)
    text = r.choice(texts.COMPLAINT_TEXT[lang][kind])
    if pii is not None:
        aadhaar, phone = pii
        phone_only, both = texts.PII_SUFFIX[lang]
        suffix = both if aadhaar else phone_only
        text += suffix.format(aadhaar=aadhaar, phone=phone)
    return text


def _pii(r: random.Random, c: Consumer, next_aadhaar: int) -> tuple[tuple[str, str] | None, int]:
    """Sometimes a consumer types a phone number, or an Aadhaar and a phone (EX-19)."""
    roll = r.random()
    if roll >= 0.07:
        return None, next_aadhaar
    phone = c.mobile or ids.mobile(c.index)
    if roll >= 0.03:
        return ("", phone), next_aadhaar
    raw = ids.aadhaar(next_aadhaar)
    aadhaar = f"{raw[:4]} {raw[4:8]} {raw[8:]}" if r.random() < 0.5 else raw
    return (aadhaar, phone), next_aadhaar + 1


def _handler(r: random.Random, pools: _Pools, kind: str, division: str, day: date) -> str:
    if kind in ("bill_dispute", "new_connection_delay"):
        return _pick(r, pools.care_by_div.get(division, []), pools.care_all, day)
    if kind == "theft_report":
        return _pick(r, pools.vig_by_div.get(division, []), pools.vig_all, day)
    return _pick(r, pools.field_by_div.get(division, []), pools.field_all, day)


def _moments(r: random.Random, month: date, count: int) -> list[datetime]:
    span = (add_months(month, 1) - month).days
    return sorted(
        at(month + timedelta(days=r.randrange(span)), r.randint(7, 22), r.randint(0, 59))
        for _ in range(count)
    )


@cache
def complaints(world: World) -> tuple[Complaint, ...]:
    """About 1.2% of live consumers complain each month, more in summer and the monsoon."""
    pools = _pools(world)
    apps = applications(world)
    out: list[Complaint] = []
    next_aadhaar = 700_000  # complaint-text Aadhaar numbers (EX-19) start here
    for m, month in enumerate(world.month_starts):
        r = world.rng("billing", "complaints", m)
        live = [c for c in world.consumers if c.connected < month]
        count = round(len(live) * COMPLAINT_RATE * _MONTH_FACTOR[month.month - 1])
        weights = type_weights(month.month)
        for k, t in enumerate(_moments(r, month, count), start=1):
            kind = r.choices(texts.COMPLAINT_TYPES, weights=weights)[0]
            app: Application | None = None
            if kind == "new_connection_delay":
                waiting = [a for a in apps if a.applied_at + timedelta(days=7) <= t < a.released_at]
                app = r.choice(waiting) if waiting else None
                kind = kind if app else "bill_dispute"
            c = r.choice(live)
            pii, next_aadhaar = _pii(r, c, next_aadhaar)
            division = app.division if app else c.division
            hours = r.uniform(*_RESOLVE_HOURS[kind])
            assigned = t + timedelta(minutes=r.randint(5, 120))
            resolved = max(assigned + timedelta(minutes=30), t + timedelta(hours=hours))
            out.append(
                Complaint(
                    number=f"CMP{month:%y%m}{k:05d}",
                    consumer_number=None if app else c.number,
                    application_number=app.number if app else None, kind=kind,
                    channel=r.choices(_CHANNELS, weights=_CHANNEL_WEIGHT)[0],
                    language=texts.complaint_language(c.language),
                    description=complaint_text(r, kind, c.language, pii), division=division,
                    section=app.section if app else c.section, registered_at=t,
                    assigned_to=_handler(r, pools, kind, division, t.date()),
                    assigned_at=assigned,
                    in_progress_at=assigned + (resolved - assigned) * r.uniform(0.05, 0.3),
                    resolved_at=resolved, closed_at=resolved + timedelta(hours=r.randint(12, 72)),
                )
            )  # fmt: skip
    return tuple(out)


# ---------------------------------------------------------------- service desk

_PRIORITIES = ("P1", "P2", "P3", "P4")
_PRIORITY_WEIGHT = (3, 15, 55, 27)
_RESOLVE_BY_PRIORITY = {"P1": (2, 8), "P2": (4, 24), "P3": (8, 96), "P4": (24, 240)}


def _elapsed_days(t: datetime) -> float:
    return (t - at(ITSM_GO_LIVE, 0)).total_seconds() / 86_400


def _numbering() -> tuple[float, float]:
    """Counter rate and base so that the two planted tickets carry their fixed numbers.

    Incidents share the service desk's counter with requests and changes, so numbers advance
    faster than incidents arrive."""
    n12 = int(facts.TICKET_EX12.split("-")[1])
    n38 = int(facts.TICKET_EX38.split("-")[1])
    rate = (n38 - n12) / (_elapsed_days(EX38_CREATED) - _elapsed_days(EX12_CREATED))
    return rate, n12 - rate * _elapsed_days(EX12_CREATED)


def _it(world: World) -> tuple[list[Employee], list[Employee], list[Employee]]:
    it = [e for e in world.staff if e.department == "IT"]
    managers = [e for e in it if e.designation == "Manager (IT)"]
    execs = [e for e in it if e.designation == "IT Executive"]
    field_it = [e for e in it if e.designation == "Field IT Support"]
    return managers, execs, field_it


def _planted(world: World) -> list[Incident]:
    managers, execs, field_it = _it(world)
    d1_it = next((e for e in field_it if e.division == "D1"), execs[0])
    section = "D1S2E1"
    at_section = [e for e in world.staff if e.office == section and e.status == "active"]
    reader = next((e for e in at_section if e.designation == "Meter Reader"), None)
    raiser = reader or (at_section[0] if at_section else world.staff[0])
    t = EX12_CREATED
    division = next(d.name for d in world.network.divisions if d.code == "D1")
    ex12_notes = (
        WorkNote(t + timedelta(minutes=25), d1_it.code,
                 f"Assigned to field IT support, {division}."),
        WorkNote(t + timedelta(hours=3, minutes=50), d1_it.code,
                 "Device logs show the sync queue stuck; uploads fail with a certificate error "
                 "after the app update."),
        WorkNote(at(date(2026, 12, 4), 12, 10), d1_it.code,
                 "Reinstalled the app on two handhelds; sync works for an hour, then fails again."),
        WorkNote(at(date(2026, 12, 9), 17, 45), d1_it.code,
                 f"Escalated to {facts.SLA_VENDOR} under AMC {facts.SLA_CONTRACT_NO}; vendor "
                 "ticket opened."),
        WorkNote(at(date(2026, 12, 15), 10, 20), d1_it.code,
                 "Workaround: readers export readings over USB at the section office until the "
                 "vendor patch arrives."),
        WorkNote(at(date(2026, 12, 18), 16, 20), d1_it.code,
                 "Vendor patch installed on all handhelds of the section; readings sync again."),
    )  # fmt: skip
    ex12 = Incident(
        number=facts.TICKET_EX12, title="Spot-billing handheld not syncing readings",
        description=f"Handhelds in section {section} keep readings in the outbox; the bill "
                    "run cannot start for the routes read this week.",
        category="handheld", priority="P2", raised_by=raiser.code, raised_from=section,
        assignee=d1_it.code, created_at=t, assigned_at=t + timedelta(minutes=25),
        in_progress_at=t + timedelta(hours=3, minutes=50), awaiting_approval_at=None,
        approval_from=None, approved_at=None, resolved_at=at(date(2026, 12, 18), 16, 20),
        closed_at=at(date(2026, 12, 20), 16, 20), notes=ex12_notes,
    )  # fmt: skip
    engineers = [
        e for e in world.staff if e.designation == "Junior Engineer" and e.status == "active"
    ]
    je = engineers[0] if engineers else world.staff[0]
    approver = managers[0] if managers else execs[0]
    exec_ = execs[1 % len(execs)]
    t = EX38_CREATED
    waiting = at(date(2026, 12, 15), 9, 50)
    ex38_notes = (
        WorkNote(t + timedelta(minutes=35), exec_.code, "Picked up from the queue."),
        WorkNote(t + timedelta(hours=3, minutes=5), exec_.code,
                 "Remote session taken: the soft token on the field tablet is out of sync."),
        WorkNote(waiting, exec_.code,
                 f"Token reset needs approval from Manager (IT) ({approver.code}) under the "
                 "access policy; approval requested."),
        WorkNote(at(date(2026, 12, 17), 15, 30), exec_.code,
                 "Approved; token reset and VPN tested with the user."),
    )  # fmt: skip
    ex38 = Incident(
        number=facts.TICKET_EX38, title="VPN not connecting on field tablet",
        description="VPN fails at the token step on the field tablet; cannot post readings "
                    "or check consumer accounts from site.",
        category="vpn", priority="P3", raised_by=je.code, raised_from=je.office,
        assignee=exec_.code, created_at=t, assigned_at=t + timedelta(minutes=35),
        in_progress_at=t + timedelta(hours=3, minutes=5), awaiting_approval_at=waiting,
        approval_from=approver.code, approved_at=at(date(2026, 12, 17), 14, 50),
        resolved_at=at(date(2026, 12, 17), 15, 30), closed_at=at(date(2026, 12, 19), 15, 30),
        notes=ex38_notes,
    )  # fmt: skip
    return [ex12, ex38]


@cache
def incidents(world: World) -> tuple[Incident, ...]:
    """Incidents staff raise to IT from the service-desk go-live to the end of the window."""
    _, execs, field_it = _it(world)
    raisers = [e for e in world.staff if e.department != "IT"]
    planted = _planted(world)
    reserved = {int(p.number.split("-")[1]) for p in planted}
    rate, base = _numbering()
    end = add_months(world.month_starts[-1], 1)
    drafts: list[tuple[datetime, random.Random]] = []
    day = ITSM_GO_LIVE
    while day < end:
        r = world.rng("billing", "itsm", day.isoformat())
        count = r.randint(5, 11) if day.weekday() < 5 else r.randint(0, 3)
        for _ in range(count):
            drafts.append((at(day, r.randint(8, 19), r.randint(0, 59)), r))
        day += timedelta(days=1)
    drafts.sort(key=lambda d: d[0])
    out: list[Incident] = list(planted)
    marks = sorted((p.created_at, int(p.number.split("-")[1])) for p in planted)
    last = 0
    for t, r in drafts:
        # Requests share the counter, so an incident takes a number a little behind the clock;
        # that leaves room before each planted number.
        number = max(last + 1, int(base + rate * _elapsed_days(t)) - 5)
        passed = [n for when, n in marks if when <= t]
        upcoming = [n for when, n in marks if when > t]
        if passed:
            number = max(number, max(passed) + 1)
        if upcoming and number >= upcoming[0]:
            number = last + 1  # just before a planted number: take the next free one
        while number in reserved:
            number += 1
        last = number
        out.append(
            _incident(
                r, number=f"INC-{number}", t=t, raisers=raisers, execs=execs, field_it=field_it
            )
        )
    out.sort(key=lambda i: i.created_at)
    return tuple(out)


def _incident(  # noqa: PLR0913 - the parts of one ticket
    r: random.Random,
    *,
    number: str,
    t: datetime,
    raisers: list[Employee],
    execs: list[Employee],
    field_it: list[Employee],
) -> Incident:
    weights = [34 if t.date() >= facts.PO_DATE else 18, 15, 15, 15, 20, 10]
    category = r.choices(texts.TICKET_CATEGORIES, weights=weights)[0]
    title, description = r.choice(texts.TICKET_TEXT[category])
    raiser = r.choice([e for e in raisers if _active(e, t.date())] or raisers)
    local = [e for e in field_it if e.division == raiser.division]
    pool = local if category in ("handheld", "network") and local else execs
    assignee = r.choice(pool)
    priority = r.choices(_PRIORITIES, weights=_PRIORITY_WEIGHT)[0]
    assigned = t + timedelta(minutes=r.randint(5, 60))
    started = assigned + timedelta(minutes=r.randint(15, 240))
    waiting: datetime | None = None
    approved: datetime | None = None
    approver: str | None = None
    if category in ("vpn", "email", "billing_app") and r.random() < 0.08:
        waiting = started + timedelta(hours=r.randint(1, 8))
        approved = waiting + timedelta(hours=r.randint(4, 72))
        approver = execs[0].code
    lo, hi = _RESOLVE_BY_PRIORITY[priority]
    resolved = (approved or started) + timedelta(hours=r.uniform(lo, hi))
    closed = resolved + timedelta(hours=48)
    notes = [WorkNote(assigned, assignee.code, r.choice(texts.WORK_NOTES["assigned"]))]
    notes.append(WorkNote(started, assignee.code, r.choice(texts.WORK_NOTES["in_progress"])))
    if waiting is not None:
        notes.append(WorkNote(waiting, assignee.code, texts.WORK_NOTES["awaiting_approval"][0]))
    notes.append(WorkNote(resolved, assignee.code, r.choice(texts.WORK_NOTES["resolved"])))
    return Incident(
        number=number, title=title, description=description, category=category,
        priority=priority, raised_by=raiser.code, raised_from=raiser.office,
        assignee=assignee.code, created_at=t, assigned_at=assigned, in_progress_at=started,
        awaiting_approval_at=waiting, approval_from=approver, approved_at=approved,
        resolved_at=resolved, closed_at=closed, notes=tuple(notes),
    )  # fmt: skip


# ---------------------------------------------------------------- procurement

VENDORS: tuple[tuple[str, str, str, str], ...] = (
    ("V001", facts.BIDS[0].vendor, "Bhubaneswar", "IT hardware"),
    ("V002", facts.BIDS[1].vendor, "Cuttack", "IT hardware and support"),
    ("V003", facts.BIDS[2].vendor, "Bhubaneswar", "Field devices"),
    ("V004", "Konark Cables and Conductors Pvt Ltd (synthetic)", "Cuttack", "Cables"),
    ("V005", "Chilika Meter Works Pvt Ltd (synthetic)", "Khordha", "Energy meters"),
    ("V006", "Dhauli Transformers Ltd (synthetic)", "Bhubaneswar", "Distribution transformers"),
    ("V007", "Puri Office Supplies (synthetic)", "Puri", "Stationery and printing"),
)
SLA_START = date(2026, 4, 1)
SLA_END = date(2027, 3, 31)
SLA_BAD_MONTH = date(2026, 10, 1)  # planted: rural response breaches after the cyclone (EX-34)


def vendor_code(name: str) -> str:
    return next(code for code, vendor, _, _ in VENDORS if vendor == name)


def awarded_bid() -> facts.Bid:
    return next(b for b in facts.BIDS if b.vendor == facts.AWARDED_VENDOR)


def procurement_rows() -> dict[str, list[Row]]:
    awarded = vendor_code(facts.AWARDED_VENDOR)
    return {
        "procurement.vendors": list(VENDORS),
        "procurement.tenders": [
            (
                facts.TENDER_NO,
                facts.TENDER_TITLE,
                facts.TENDER_OPENED - timedelta(days=30),
                facts.TENDER_OPENED,
                facts.PO_QUANTITY,
                "awarded",
                awarded,
            )
        ],
        "procurement.bids": [
            (
                facts.TENDER_NO,
                vendor_code(b.vendor),
                b.price_per_unit_paise,
                b.warranty_months,
                b.delivery_weeks,
                b.ocr_accuracy_claim_pct,
                b.technical_score,
                b.remarks,
            )
            for b in facts.BIDS
        ],
        "procurement.purchase_orders": [
            (
                facts.PO_NO,
                facts.TENDER_NO,
                awarded,
                facts.PO_DATE,
                "Spot-billing handheld device with OCR camera",
                facts.PO_QUANTITY,
                awarded_bid().price_per_unit_paise,
                facts.PO_DELIVERY_DUE,
                facts.PO_LD_PCT_PER_WEEK,
                facts.PO_LD_MAX_PCT,
            )
        ],
        "procurement.sla_contracts": [
            (
                facts.SLA_CONTRACT_NO,
                vendor_code(facts.SLA_VENDOR),
                "Comprehensive maintenance of spot-billing handhelds and billing app support",
                SLA_START,
                SLA_END,
                facts.SLA_UPTIME_PCT,
                facts.SLA_RESPONSE_HOURS_URBAN,
                facts.SLA_RESPONSE_HOURS_RURAL,
                facts.SLA_PENALTY_PCT_PER_HOUR,
                facts.SLA_PENALTY_MAX_PCT,
                facts.SLA_QUARTERLY_FEE_PAISE,
            )
        ],
    }


def delivery_rows(world: World) -> list[Timed]:
    """Handheld deliveries against the PO: TrueRead's batches, so both databases agree."""
    out: list[Timed] = []
    for k, (day, quantity) in enumerate(sorted(handheld_batches(world)), start=1):
        t = at_midnight(day)
        out.append((t, (facts.PO_NO, k, t, quantity, f"GRN/{day:%Y}/{4100 + k}")))
    return out


def sla_rows(world: World) -> list[Timed]:
    """Monthly SLA reports, published on the 5th of the next month."""
    out: list[Timed] = []
    month = SLA_START
    end = min(add_months(world.month_starts[-1], 1), SLA_END)
    while month < end:
        r = world.rng("billing", "sla", month.isoformat())
        bad = month == SLA_BAD_MONTH
        breaches_u = r.randint(0, 1)
        breaches_r = 7 if bad else r.randint(0, 2)
        beyond = sum(r.uniform(0.5, 2) for _ in range(breaches_u))
        beyond += sum(r.uniform(1, 4) for _ in range(breaches_r)) if not bad else 21.5
        hours = round(beyond * 2) / 2
        reported = at(add_months(month, 1).replace(day=5), 10)
        penalty = round(
            facts.SLA_QUARTERLY_FEE_PAISE * facts.SLA_PENALTY_PCT_PER_HOUR * hours / 100
        )
        out.append((reported, (
            facts.SLA_CONTRACT_NO, month, reported,
            96.4 if bad else round(r.uniform(98.2, 99.7), 2),
            r.randint(60, 120), r.randint(25, 60),
            round(r.uniform(1.8, 3.4), 1), 27.5 if bad else round(r.uniform(9, 18), 1),
            breaches_u, breaches_r, hours, penalty,
        )))  # fmt: skip
        month = add_months(month, 1)
    return out
