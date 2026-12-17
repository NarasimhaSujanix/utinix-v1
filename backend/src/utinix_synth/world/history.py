"""Each consumer's months: true use, the meter reading TrueRead takes, the bill, the payments.

One function produces all of it from a per-consumer random stream, so TrueRead's readings and
billing's bills are always the same story: a door-locked visit is billed on average, the next
good reading carries the catch-up, a late payer pays delayed payment surcharge on the next bill.

Times are IST. Events after ``WorldConfig.now`` exist here too: the live feed writes them as the
clock reaches them.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal

from utinix_synth.world.config import IST
from utinix_synth.world.consumers import Consumer
from utinix_synth.world.tariff import charges, order_for

ReadingStatus = Literal["OK", "DL", "MD", "ND", "NR"]  # ok, door locked, meter defective,
#                                                        no display, not read
PayMode = Literal["upi", "online", "counter", "collection_drive", "cheque"]
BillBasis = Literal["actual", "average", "adjustment"]

READING_STATUS_TEXT: dict[str, str] = {
    "OK": "Read",
    "DL": "Door locked",
    "MD": "Meter defective",
    "ND": "No display",
    "NR": "Not read",
}
SEASON = (0.82, 0.85, 1.0, 1.25, 1.38, 1.30, 1.12, 1.08, 1.10, 1.02, 0.90, 0.80)  # Jan..Dec
AGRI_SEASON = (1.10, 1.30, 1.45, 1.40, 1.20, 0.70, 0.40, 0.35, 0.45, 0.80, 1.00, 1.05)
OCR_DIP_MONTH = date(
    2026, 7, 1
)  # planted: readings taken in July 2026 (monsoon glare, new firmware)


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


@dataclass(frozen=True, slots=True)
class Reading:
    scheduled: datetime
    taken: datetime | None  # None: not read
    source: Literal["route", "ami"]
    reader: str | None  # employee code; None for remote reads
    status: ReadingStatus
    register_prev: int  # register at the previous visit with a good reading
    register_curr: int | None  # the meter's actual register, when it could be seen
    reader_entry: int | None  # what the reader typed
    ocr_value: int | None  # what OCR read from the photo
    ocr_confidence: float | None
    photo_key: str | None  # object key of the photo, when one was taken


@dataclass(frozen=True, slots=True)
class Payment:
    receipt: str
    paid_at: datetime
    amount: int  # paise
    mode: PayMode


@dataclass(frozen=True, slots=True)
class Bill:
    number: str
    bill_date: datetime
    due_date: date
    tariff: str
    basis: BillBasis
    billed_kwh: int
    energy: int
    fixed: int
    duty: int
    meter_rent: int
    arrears: int  # unpaid balance carried in
    dps: int  # delayed payment surcharge on those arrears
    rebate: int  # prompt-payment rebate earned on the previous bill (a credit)

    @property
    def current(self) -> int:
        return self.energy + self.fixed + self.duty + self.meter_rent

    @property
    def payable(self) -> int:
        return self.arrears + self.current + self.dps - self.rebate


@dataclass(frozen=True, slots=True)
class ConsumerMonth:
    month: date  # first day of the consumption month
    index: int
    true_kwh: int  # energy actually used
    recorded_kwh: int  # what the meter registered (less when tampered)
    reading: Reading
    bill: Bill
    payments: tuple[Payment, ...]  # made against this bill (may land after the next bill)


RouteDelay = Callable[[str, int], int]  # (route, month index) -> days late


def consumer_history(  # noqa: PLR0913 - one consumer's whole story, kept in one place
    seed: int,
    c: Consumer,
    *,
    first_month: date,
    months: int,
    reading_day: int,
    route_delay: RouteDelay,
) -> list[ConsumerMonth]:
    rng = random.Random(f"{seed}:consumer:{c.index}")
    register = rng.randint(500, 60_000) if c.connected < first_month else 0
    last_good_register = register
    balance = rng.randint(2_000, 20_000) * 100 if c.behaviour == "defaulter" else 0
    recent: list[int] = []
    provisional = 0
    rebate_due = 0
    pending: list[Payment] = []
    out: list[ConsumerMonth] = []

    for m in range(months):
        month = add_months(first_month, m)
        month_end = add_months(first_month, m + 1)
        if c.connected >= month_end:
            continue
        share = (
            1.0
            if c.connected <= month
            else (month_end - c.connected).days / (month_end - month).days
        )
        season = (AGRI_SEASON if c.category == "IRR" else SEASON)[month.month - 1]
        growth = 1.03 ** (m / 12)
        true_kwh = round(c.base_kwh * season * growth * rng.lognormvariate(0, 0.12) * share)
        if c.vacant_from is not None and c.vacant_from <= m < c.vacant_from + c.vacant_months:
            true_kwh = 0
        recorded = (
            round(true_kwh * 0.35) if c.theft_from is not None and m >= c.theft_from else true_kwh
        )
        register += recorded

        reading = _reading(
            rng,
            c,
            reading_month=month_end,
            m=m,
            register=register,
            last_good=last_good_register,
            reading_day=reading_day,
            route_delay=route_delay,
        )
        if reading.status == "OK":
            units = max(0, register - last_good_register - provisional)
            basis: BillBasis = "adjustment" if provisional else "actual"
            recent = [*recent, register - last_good_register if not provisional else units][-3:]
            last_good_register, provisional = register, 0
        else:
            units = round(sum(recent) / len(recent)) if recent else round(c.base_kwh * share)
            basis, provisional = "average", provisional + units

        bill_at = reading.taken or reading.scheduled + timedelta(days=1)
        for p in [p for p in pending if p.paid_at < bill_at]:
            balance -= p.amount
        pending = [p for p in pending if p.paid_at >= bill_at]
        order = order_for(month)
        ch = charges(order, c.category, units, c.load_kw, c.meter_type)
        dps = round(max(0, balance) * order.dps_pct_per_month / 100)
        bill = Bill(
            number=f"B{month_end:%Y%m}{c.index:07d}", bill_date=bill_at,
            due_date=bill_at.date() + timedelta(days=order.due_days), tariff=order.code,
            basis=basis, billed_kwh=units, energy=ch.energy, fixed=ch.fixed, duty=ch.duty,
            meter_rent=ch.meter_rent, arrears=balance, dps=dps, rebate=rebate_due,
        )  # fmt: skip
        balance = bill.payable
        payments = _payments(rng, c, bill, m)
        paid_on_time = sum(p.amount for p in payments if p.paid_at.date() <= bill.due_date)
        rebate_due = (
            round(ch.energy * order.prompt_rebate_pct / 100)
            if paid_on_time >= bill.payable > 0
            else 0
        )
        pending.extend(payments)
        out.append(ConsumerMonth(month, m, true_kwh, recorded, reading, bill, tuple(payments)))
    return out


def _reading(  # noqa: PLR0913 - the parts of one visit
    rng: random.Random,
    c: Consumer,
    *,
    reading_month: date,
    m: int,
    register: int,
    last_good: int,
    reading_day: int,
    route_delay: RouteDelay,
) -> Reading:
    if c.route is None:  # smart meter or HT: read remotely at 02:00 on the 1st
        at = datetime.combine(reading_month, time(2, 0), IST)
        ok = rng.random() > 0.005
        return Reading(at, at if ok else None, "ami", None, "OK" if ok else "NR", last_good,
                       register if ok else None, None, None, None, None)  # fmt: skip
    scheduled = datetime.combine(reading_month.replace(day=reading_day), time(9, 0), IST)
    spread = (c.route_seq * 3) // 300  # a route takes about three days to walk
    late = route_delay(c.route, m)
    taken = scheduled + timedelta(days=spread + late, minutes=rng.randint(0, 8 * 60))
    roll = rng.random()
    vacant = c.vacant_from is not None and c.vacant_from <= m < c.vacant_from + c.vacant_months
    status: ReadingStatus = (
        "OK" if vacant else "NR" if roll < 0.010 else "DL" if roll < 0.050 else "MD" if roll < 0.056
        else "ND" if roll < 0.060 else "OK"
    )  # fmt: skip
    if status == "NR":
        return Reading(
            scheduled, None, "route", None, "NR", last_good, None, None, None, None, None
        )
    photo = f"trueread/{reading_month:%Y/%m}/{c.route}/{c.meter_serial}.jpg"
    if status != "OK":  # a photo of the locked door or the dead meter, no register
        return Reading(
            scheduled, taken, "route", None, status, last_good, None, None, None, None, photo
        )
    entry = _misread(rng, register) if rng.random() < 0.01 else register
    accuracy = 0.83 if reading_month == OCR_DIP_MONTH else 0.945
    correct = rng.random() < accuracy
    ocr = register if correct else _misread(rng, register)
    confidence = round(rng.uniform(0.86, 0.995) if correct else rng.uniform(0.42, 0.9), 3)
    return Reading(
        scheduled, taken, "route", None, "OK", last_good, register, entry, ocr, confidence, photo
    )


def _misread(rng: random.Random, value: int) -> int:
    """One digit wrong, the way OCR and tired eyes get it wrong (6/8, 1/7, 3/8, 0/8)."""
    digits = list(f"{value:05d}")
    k = rng.randrange(len(digits))
    swap = {"6": "8", "8": "6", "1": "7", "7": "1", "3": "8", "0": "8", "5": "6", "9": "8"}
    digits[k] = swap.get(digits[k], str((int(digits[k]) + 1) % 10))
    return int("".join(digits))


def _payments(rng: random.Random, c: Consumer, bill: Bill, m: int) -> list[Payment]:
    if bill.payable <= 0:
        return []
    due = datetime.combine(bill.due_date, time(0, 0), IST)

    def at(days: int) -> datetime:
        day = max(bill.bill_date + timedelta(hours=2), due + timedelta(days=days))
        return day.replace(hour=rng.randint(8, 20), minute=rng.randint(0, 59))

    if c.behaviour == "prompt":
        plan = [(1.0, at(-rng.randint(0, 10)))]
    elif c.behaviour == "late":
        plan = [(1.0, at(rng.randint(3, 35)))]
    elif c.behaviour == "irregular":
        plan = [(rng.uniform(0.4, 1.0), at(rng.randint(-5, 25)))] if rng.random() < 0.65 else []
    else:
        plan = [(rng.uniform(0.2, 0.6), at(rng.randint(0, 40)))] if rng.random() < 0.2 else []
    modes: tuple[PayMode, ...] = (
        "upi",
        "upi",
        "online",
        "counter",
        "counter",
        "collection_drive",
        "cheque",
    )
    return [
        Payment(f"R{c.index:07d}{m:02d}{k}", when, round(bill.payable * share), rng.choice(modes))
        for k, (share, when) in enumerate(plan)
    ]
