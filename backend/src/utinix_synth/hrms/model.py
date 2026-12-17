"""Pure HRMS row builders: org structure, employees, job history and the leave ledger.

Nothing here touches a database, so unit tests exercise every rule directly. All randomness comes
from ``world.rng("hrms", ...)``; every date comes from the world (joining dates, ``world.now``,
the month range). Field names of the row dataclasses are the database column names.

Leave is modelled as a ledger per employee and leave type: credits (monthly or half-yearly
accrual, or a day earned for holiday restoration work) and debits (approved applications, at the
moment of approval). An application is approved only if the balance covers it at that moment, so
balances are never negative at any point in time, including the live feed.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Literal
from uuid import UUID

from utinix_synth.world import World, names
from utinix_synth.world.config import IST, ORG_SHORT
from utinix_synth.world.facts import LEAVE_TYPES, LeaveType
from utinix_synth.world.history import add_months
from utinix_synth.world.staff import DEPARTMENTS, Employee, Employment, OfficeLevel

STREAM = "hrms"

# Rules the leave notes in world/facts.py state in words, as numbers so SQL can check them.
# tests/unit/test_synth_hrms.py asserts each one still appears in the note text.
ML_QUALIFYING_DAYS = 80  # contract staff: days worked in the 12 months before expected delivery
ML_QUALIFYING_WINDOW_MONTHS = 12
ML_FULL_ENTITLEMENT_CHILDREN = 2  # 26 weeks (per_event_days) for the first two children
ML_REDUCED_WEEKS = 12  # from the third child
PTL_WITHIN_MONTHS = 6
CO_VALID_DAYS = 90
CL_MAX_DAYS_AT_A_TIME = 5
HOLIDAY_WORK = "CO"  # earned by field staff for holiday restoration work, not accrued

# HRMS configuration the documents do not state: how a yearly entitlement is credited.
ACCRUAL: dict[str, Literal["monthly", "half-yearly", "yearly"]] = {
    "EL": "monthly",  # "accrues at 2.5 days a month"
    "CL": "yearly",  # credited on 1 January (pro rata for joiners); lapses on 31 December
    "HPL": "half-yearly",
    "SL": "half-yearly",
}
_ACCRUAL_MONTHS = {"monthly": 1, "half-yearly": 6, "yearly": 12}
GENDER_ONLY: dict[str, str] = {"ML": "F", "PTL": "M"}
APPROVER_GRADES = ("E6", "E7", "E8", "E9")  # the rule in Employee.groups
FIRST_BALANCE_YEAR = 2025
FIELD_DEPARTMENTS = tuple(d.code for d in DEPARTMENTS if "field-staff" in d.groups)
LEAVE: dict[str, LeaveType] = {t.code: t for t in LEAVE_TYPES}

FinalStatus = Literal["approved", "rejected", "cancelled"]
_REASONS: dict[str, tuple[str, ...]] = {
    "EL": ("Family function", "Travel to native place", "Personal work", "Festival at home"),
    "CL": ("Personal work", "Domestic work", "School meeting for child", "Bank work"),
    "HPL": ("Medical treatment, certificate attached",),
    "SL": ("Fever, certificate attached", "Medical treatment, certificate attached"),
    "CO": ("Compensatory off for holiday restoration work",),
    "ML": ("Maternity",),
    "PTL": ("Paternity",),
}


def at(day: date, hour: int = 0, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=IST)


def ist_date(moment: datetime) -> date:
    return moment.astimezone(IST).date()


def horizon(world: World) -> datetime:
    """End of the world's last month: the live feed never runs past it."""
    return at(add_months(world.month_starts[-1], 1))


def grade_rank(code: str) -> int:
    """NE1 < NE2 < NE3 < E1 < ... < E9."""
    return int(code[2:]) if code.startswith("NE") else 10 + int(code[1:])


def groups_for(department: str, grade: str) -> tuple[str, ...]:
    """Utinix access groups from HRMS fields: the same rule as ``Employee.groups``."""
    dept = next(d for d in DEPARTMENTS if d.code == department)
    extra = ("approvers",) if grade in APPROVER_GRADES else ()
    return tuple(dict.fromkeys(("all-staff", *dept.groups, *extra)))


# ----------------------------------------------------------------------------- org structure


@dataclass(frozen=True, slots=True)
class Grade:
    code: str
    rank: int
    cadre: str


@dataclass(frozen=True, slots=True)
class Department:
    code: str
    name: str
    head_code: str


@dataclass(frozen=True, slots=True)
class Office:
    code: str
    name: str
    level: OfficeLevel
    parent_code: str | None
    division_code: str | None
    town: str
    pin: int


@dataclass(frozen=True, slots=True)
class Designation:
    code: str
    title: str
    department_code: str
    grade_code: str
    office_level: OfficeLevel
    employment_type: Employment


def grades(world: World) -> tuple[Grade, ...]:
    codes = sorted({e.grade for e in world.staff}, key=grade_rank)
    return tuple(
        Grade(c, grade_rank(c), "non-executive" if c.startswith("NE") else "executive")
        for c in codes
    )


def department_heads(world: World) -> dict[str, str]:
    """The most senior person of each department: the one who reports outside it."""
    dept_of = {e.code: e.department for e in world.staff}
    heads: dict[str, str] = {}
    for e in world.staff:
        if e.manager is None or dept_of[e.manager] != e.department:
            if e.department in heads:
                raise ValueError(f"two heads in {e.department}")
            heads[e.department] = e.code
    return heads


def departments(world: World) -> tuple[Department, ...]:
    heads = department_heads(world)
    return tuple(Department(d.code, d.name, heads[d.code]) for d in DEPARTMENTS if d.code in heads)


def offices(world: World) -> tuple[Office, ...]:
    """HQ (at the first division's town, the circle headquarters) and the network's offices."""
    net = world.network
    divs = {d.code: d for d in net.divisions}
    hq = net.divisions[0]
    out = [Office("HQ", f"{ORG_SHORT} Corporate Office", "hq", None, None, hq.town, hq.pin)]
    out += [
        Office(d.code, f"{d.name} Division", "division", "HQ", d.code, d.town, d.pin)
        for d in net.divisions
    ]
    out += [
        Office(
            s.code, f"{s.name} Sub-division", "subdivision", s.division, s.division,
            divs[s.division].town, divs[s.division].pin,
        )
        for s in net.subdivisions
    ]  # fmt: skip
    out += [
        Office(e.code, f"{e.name} Section", "section", e.subdivision, e.division,
               divs[e.division].town, e.pin)
        for e in net.sections
    ]  # fmt: skip
    return tuple(out)


def designations(world: World) -> tuple[Designation, ...]:
    seen: dict[str, Designation] = {}
    for e in world.staff:
        if e.designation not in seen:
            seen[e.designation] = Designation(
                f"DSG{len(seen) + 1:03d}", e.designation, e.department, e.grade,
                e.office_level, e.employment,
            )  # fmt: skip
    return tuple(seen.values())


# ----------------------------------------------------------------------------- employees


@dataclass(frozen=True, slots=True)
class EmployeeRecord:
    code: str
    id: UUID
    given_name: str
    surname: str
    gender: str
    birth_date: date
    aadhaar: str
    personal_mobile: str
    home_address: str
    official_email: str
    languages: tuple[str, ...]
    department_code: str
    designation_code: str
    grade_code: str
    office_code: str
    employment_type: str
    joined_on: date
    left_on: date | None
    status: str
    manager_code: str | None


def left_at(e: Employee) -> datetime | None:
    """The moment someone leaves: the start of their leaving date."""
    return None if e.left is None else at(e.left)


def employee_records(world: World, until: datetime) -> list[EmployeeRecord]:
    """Everyone who joined before ``until``, with their status as of ``until``."""
    office_by_code = {o.code: o for o in offices(world)}
    desig = {d.title: d.code for d in designations(world)}
    out: list[EmployeeRecord] = []
    for e in world.staff:
        if at(e.joined) >= until:
            continue
        gone = left_at(e)
        has_left = gone is not None and gone < until
        status = "left" if has_left else ("active" if e.status == "left" else e.status)
        office = office_by_code[e.office]
        address = names.address(world.rng(STREAM, "address", e.code), office.town, office.pin)
        out.append(
            EmployeeRecord(
                e.code, world.config.uid("hrms.employee", e.code), e.given_name, e.surname,
                e.gender, e.birth_date, e.aadhaar, e.mobile, address, e.email, e.languages,
                e.department, desig[e.designation], e.grade, e.office, e.employment, e.joined,
                e.left if has_left else None, status, e.manager,
            )
        )  # fmt: skip
    return out


@dataclass(frozen=True, slots=True)
class Posting:
    id: UUID
    employee_code: str
    seq: int
    event: str  # joined, transfer, promotion
    effective_from: date
    effective_to: date | None
    department_code: str
    designation_code: str
    grade_code: str
    office_code: str


def _lower(d: Designation, ladder: Sequence[Designation]) -> Designation | None:
    """The next lower designation in the same department and employment type."""
    below = [
        x
        for x in ladder
        if x.department_code == d.department_code
        and x.employment_type == d.employment_type
        and grade_rank(x.grade_code) < grade_rank(d.grade_code)
    ]
    return max(below, key=lambda x: grade_rank(x.grade_code), default=None)


def _postings_chain(
    world: World, e: Employee, ladder: Sequence[Designation], by_level: dict[str, list[Office]]
) -> tuple[list[tuple[Designation, str]], list[str], list[date]]:
    """Walk back from the current posting: (designation, office) newest first, event kinds."""
    r = world.rng(STREAM, "postings", e.code)
    end = e.left or world.now.date()
    span = (end - e.joined).days
    k = r.randint(0, min(3, span // 1200)) if span > 400 else 0
    dates = sorted({e.joined + timedelta(days=r.randint(180, span - 30)) for _ in range(k)})
    by_title = {d.title: d for d in ladder}
    division_of = {o.code: o.division_code for level in by_level.values() for o in level}
    cur, office = by_title[e.designation], e.office
    chain = [(cur, office)]
    kinds: list[str] = []
    for _ in dates:
        lower = _lower(cur, ladder) if e.employment == "regular" else None
        others = [o.code for o in by_level[cur.office_level] if o.code != office]
        if lower is not None and (not others or r.random() < 0.5):
            pool = [
                o.code
                for o in by_level[lower.office_level]
                if division_of[office] is None or o.division_code in (None, division_of[office])
            ]
            kinds.append("promotion")
            cur, office = lower, r.choice(pool)
        elif others:
            kinds.append("transfer")
            office = r.choice(others)
        else:
            break
        chain.append((cur, office))
    return chain, kinds, dates[len(dates) - len(kinds) :]


def job_history(world: World, until: datetime) -> list[Posting]:
    """Postings per person: joining, then transfers and promotions up to the current posting."""
    ladder = designations(world)
    by_level: dict[str, list[Office]] = defaultdict(list)
    for o in offices(world):
        by_level[o.level].append(o)
    out: list[Posting] = []
    for e in world.staff:
        chain, kinds, dates = _postings_chain(world, e, ladder, by_level)
        starts = [e.joined, *dates]
        events = ["joined", *reversed(kinds)]
        steps = list(reversed(chain))
        gone = left_at(e)
        for i, (desig, office) in enumerate(steps):
            if at(starts[i]) >= until:
                break
            if i + 1 < len(steps):
                nxt = starts[i + 1]
                to = nxt - timedelta(days=1) if at(nxt) < until else None
            else:
                to = e.left - timedelta(days=1) if e.left and gone and gone < until else None
            out.append(
                Posting(
                    world.config.uid("hrms.posting", f"{e.code}:{i + 1}"), e.code, i + 1,
                    events[i], starts[i], to, e.department, desig.code, desig.grade_code, office,
                )
            )  # fmt: skip
    return out


# ----------------------------------------------------------------------------- leave types


@dataclass(frozen=True, slots=True)
class LeaveTypeRow:
    code: str
    name: str
    days_per_year: int
    max_accumulation: int | None
    regular: bool
    contract: bool
    per_event_days: int
    accrual: str
    lapses_at_year_end: bool
    max_days_at_a_time: int | None
    valid_days: int | None
    gender: str | None
    note: str


@dataclass(frozen=True, slots=True)
class EligibilityRule:
    leave_code: str
    employment_type: str
    min_days_worked: int | None
    window_months: int | None
    full_entitlement_children: int | None
    full_days: int
    reduced_days: int | None
    within_months_of_event: int | None


def lapses_at_year_end(lt: LeaveType) -> bool:
    return lt.days_per_year > 0 and lt.max_accumulation is None


def leave_type_rows() -> list[LeaveTypeRow]:
    out: list[LeaveTypeRow] = []
    for lt in LEAVE_TYPES:
        accrual = ACCRUAL.get(lt.code) or (
            "holiday-work" if lt.code == HOLIDAY_WORK else "per-event"
        )
        out.append(
            LeaveTypeRow(
                lt.code, lt.name, lt.days_per_year, lt.max_accumulation, lt.regular, lt.contract,
                lt.per_event_days, accrual, lapses_at_year_end(lt),
                CL_MAX_DAYS_AT_A_TIME if lt.code == "CL" else None,
                CO_VALID_DAYS if lt.code == HOLIDAY_WORK else None, GENDER_ONLY.get(lt.code),
                lt.note,
            )
        )  # fmt: skip
    return out


def eligibility_rules() -> list[EligibilityRule]:
    ml, ptl = LEAVE["ML"], LEAVE["PTL"]
    reduced = ML_REDUCED_WEEKS * 7
    out: list[EligibilityRule] = []
    for kind, allowed in (("regular", ml.regular), ("contract", ml.contract)):
        if allowed:
            contract = kind == "contract"
            out.append(
                EligibilityRule(
                    "ML", kind, ML_QUALIFYING_DAYS if contract else None,
                    ML_QUALIFYING_WINDOW_MONTHS if contract else None,
                    ML_FULL_ENTITLEMENT_CHILDREN, ml.per_event_days, reduced, None,
                )
            )  # fmt: skip
    for kind, allowed in (("regular", ptl.regular), ("contract", ptl.contract)):
        if allowed:
            out.append(
                EligibilityRule(
                    "PTL", kind, None, None, None, ptl.per_event_days, None, PTL_WITHIN_MONTHS
                )
            )
    return out


def eligible_types(e: Employee) -> list[LeaveType]:
    return [
        lt
        for lt in LEAVE_TYPES
        if (lt.regular if e.employment == "regular" else lt.contract)
        and GENDER_ONLY.get(lt.code, e.gender) == e.gender
    ]


def balance_types(e: Employee) -> list[LeaveType]:
    """Leave types that carry a balance for this person (per-event types do not)."""
    return [
        lt
        for lt in eligible_types(e)
        if lt.code in ACCRUAL or (lt.code == HOLIDAY_WORK and e.department in FIELD_DEPARTMENTS)
    ]


# ----------------------------------------------------------------------------- ledger


@dataclass(slots=True)
class LedgerYear:
    opening: float
    accrued: float = 0.0
    availed: float = 0.0
    lapsed: float = 0.0

    @property
    def closing(self) -> float:
        return self.opening + self.accrued - self.availed - self.lapsed


@dataclass(frozen=True, slots=True)
class LedgerSpan:
    opening: float
    first_year: int
    last_year: int


def run_ledger(
    lt: LeaveType,
    span: LedgerSpan,
    credits: Sequence[tuple[datetime, float]],
    debits: Sequence[tuple[datetime, float]],
    until: datetime | None = None,
) -> tuple[dict[int, LedgerYear], list[bool]]:
    """Replay credits and debits in time order; a debit the balance cannot cover is refused.

    Credits above ``max_accumulation`` lapse; CL lapses on 31 December; a CO day lapses
    ``CO_VALID_DAYS`` after it was earned. Returns the per-year rows and which debits went through.
    """
    events: list[tuple[datetime, int, int]] = []  # (time, kind, index); kind orders ties
    expiry = CO_VALID_DAYS if lt.code == HOLIDAY_WORK else None
    if lapses_at_year_end(lt):
        events += [
            (at(date(y + 1, 1, 1)), 0, y) for y in range(span.first_year, span.last_year + 1)
        ]
    for i, (moment, _) in enumerate(credits):
        events.append((moment, 2, i))
        if expiry is not None:
            events.append((moment + timedelta(days=expiry), 1, i))
    events += [(moment, 3, i) for i, (moment, _) in enumerate(debits)]
    events.sort()

    balance = span.opening
    lots = [0.0] * len(credits)
    years: dict[int, LedgerYear] = {}
    accepted = [False] * len(debits)

    def year_row(y: int) -> LedgerYear:
        for yy in range(span.first_year, y + 1):
            years.setdefault(yy, LedgerYear(opening=balance))
        return years[y]

    for moment, kind, i in events:
        if until is not None and moment >= until:
            break
        y = i if kind == 0 else moment.astimezone(IST).year
        if y > span.last_year:
            break
        row = year_row(y)
        if kind == 0:  # year-end lapse
            row.lapsed += balance
            balance = 0.0
            lots = [0.0] * len(credits)
        elif kind == 1:  # a CO day expires unused
            row.lapsed += lots[i]
            balance -= lots[i]
            lots[i] = 0.0
        elif kind == 2:
            amount = credits[i][1]
            cap = lt.max_accumulation
            kept = amount if cap is None else max(0.0, min(amount, cap - balance))
            row.accrued += amount
            row.lapsed += amount - kept
            balance += kept
            lots[i] = kept
        else:
            days = debits[i][1]
            if balance + 1e-9 >= days:
                balance -= days
                row.availed += days
                accepted[i] = True
                lots = _consume(lots, days)
    year_row(span.last_year)
    return years, accepted


def _consume(lots: list[float], days: float) -> list[float]:
    out = list(lots)
    for i, left in enumerate(out):
        take = min(left, days)
        out[i] -= take
        days -= take
        if days <= 0:
            break
    return out


def _half(x: float) -> float:
    return math.floor(x * 2) / 2


def _employed_in_month(e: Employee, month: date) -> bool:
    return e.joined < add_months(month, 1) and (e.left is None or e.left > month)


def accrual_credits(e: Employee, lt: LeaveType, end: datetime) -> list[tuple[datetime, float]]:
    """Credits for a yearly entitlement, from the first balance year until ``end``."""
    out: list[tuple[datetime, float]] = []
    month = date(max(FIRST_BALANCE_YEAR, e.joined.year), 1, 1)
    step = _ACCRUAL_MONTHS[ACCRUAL[lt.code]]
    while at(month) < end:
        employed = [add_months(month, k) for k in range(step)]
        employed = [m for m in employed if _employed_in_month(e, m)]
        amount = _half(lt.days_per_year * len(employed) / 12)
        moment = at(max(month, e.joined))
        if amount > 0 and moment < end:
            out.append((moment, amount))
        month = add_months(month, step)
    return out


def opening_2025(world: World, e: Employee, lt: LeaveType) -> float:
    """Balance carried into 2025 from service before the first balance year."""
    first = date(FIRST_BALANCE_YEAR, 1, 1)
    if e.joined >= first or lt.max_accumulation is None or lt.code not in ACCRUAL:
        return 0.0
    years = (first - e.joined).days / 365.25
    net = {"EL": (5.0, 14.0), "HPL": (10.0, 18.0), "SL": (2.0, 6.0)}[lt.code]
    r = world.rng(STREAM, "opening", e.code, lt.code)
    return min(float(lt.max_accumulation), _half(years * r.uniform(*net)))


def days_worked_before(e: Employee, expected: date) -> int:
    """Working days (Monday to Saturday) employed in the 12 months before ``expected``."""
    start = expected - timedelta(days=365)
    count = 0
    d = max(start, e.joined)
    while d < expected:
        if d.weekday() != 6 and (e.left is None or d < e.left):
            count += 1
        d += timedelta(days=1)
    return count


# ----------------------------------------------------------------------------- applications


@dataclass(slots=True)
class Draft:
    employee: Employee
    leave_code: str
    from_date: date
    to_date: date
    days: float
    applied_at: datetime
    decided_at: datetime
    wish: FinalStatus
    reason: str
    event_date: date | None = None
    child_order: int | None = None
    qualifying_days_worked: int | None = None


@dataclass(frozen=True, slots=True)
class Application:
    id: UUID
    application_no: str
    employee_code: str
    leave_code: str
    from_date: date
    to_date: date
    days: float
    final_status: FinalStatus
    applied_at: datetime
    decided_at: datetime
    approver_code: str
    reason: str
    event_date: date | None
    child_order: int | None
    qualifying_days_worked: int | None

    def status_at(self, moment: datetime) -> str:
        return self.final_status if self.decided_at < moment else "applied"


@dataclass(frozen=True, slots=True)
class Credit:
    id: UUID
    employee_code: str
    leave_code: str
    credited_at: datetime
    days: float
    kind: str  # accrual, holiday_work


@dataclass(frozen=True, slots=True)
class Balance:
    employee_code: str
    year: int
    leave_code: str
    opening: float
    accrued: float
    availed: float
    lapsed: float
    closing: float
    as_of: datetime


@dataclass(frozen=True, slots=True)
class LeaveBook:
    applications: tuple[Application, ...]
    credits: tuple[Credit, ...]
    openings: dict[tuple[str, str], float] = field(hash=False)


def _decision(r: random.Random, applied: datetime, start: date) -> datetime:
    decided = applied + timedelta(minutes=r.randint(45, 60 * 60))
    return min(decided, at(start) - timedelta(hours=1))


def _applied(r: random.Random, e: Employee, start: date, lead: int) -> datetime | None:
    day = max(start - timedelta(days=lead), date(start.year, 1, 2), e.joined + timedelta(days=1))
    if day >= start:
        return None
    return at(day, r.randint(9, 17), r.randrange(0, 60, 5))


def _wish(r: random.Random) -> FinalStatus:
    roll = r.random()
    return "rejected" if roll < 0.06 else "cancelled" if roll < 0.10 else "approved"


@dataclass(frozen=True, slots=True)
class _Window:
    lo: date
    hi: date


def _place(
    r: random.Random, window: _Window, workdays: int, reserved: set[date]
) -> tuple[date, date] | None:
    """A free spell of ``workdays`` Monday-to-Saturday days inside ``window``, in one year."""
    if window.hi < window.lo:
        return None
    for _ in range(12):
        start = window.lo + timedelta(days=r.randint(0, (window.hi - window.lo).days))
        if start.weekday() == 6 or start < date(start.year, 1, 8):
            continue
        end, n = start, 1
        while n < workdays:
            end += timedelta(days=1)
            n += end.weekday() != 6
        span = [start + timedelta(days=k) for k in range((end - start).days + 1)]
        if end.year != start.year or end > window.hi or any(d in reserved for d in span):
            continue
        reserved.update(span)
        return start, end
    return None


# (spells per year, workdays per spell, notice days) per leave type
_PLAN: dict[str, tuple[tuple[int, int], tuple[int, int], tuple[int, int]]] = {
    "EL": ((1, 3), (2, 8), (5, 21)),
    "CL": ((3, 7), (1, 3), (1, 4)),
    "HPL": ((0, 1), (3, 10), (1, 3)),
    "SL": ((0, 3), (1, 4), (1, 3)),
}


def _yearly_drafts(
    r: random.Random, e: Employee, lt: LeaveType, reserved: set[date], end: datetime
) -> list[Draft]:
    out: list[Draft] = []
    spells, length, notice = _PLAN[lt.code]
    last = min(
        ist_date(end) + timedelta(days=45), e.left - timedelta(days=1) if e.left else date.max
    )
    for year in range(max(FIRST_BALANCE_YEAR, e.joined.year), ist_date(end).year + 1):
        count = r.randint(*spells)
        if lt.code == "HPL":
            count = int(r.random() < 0.15)
        window = _Window(
            max(date(year, 1, 8), e.joined + timedelta(days=30)), min(date(year, 12, 31), last)
        )
        for _ in range(count):
            placed = _place(r, window, r.randint(*length), reserved)
            if placed is None:
                continue
            start, stop = placed
            applied = _applied(r, e, start, r.randint(*notice))
            if applied is None:
                continue
            workdays = sum(
                (start + timedelta(days=k)).weekday() != 6 for k in range((stop - start).days + 1)
            )
            out.append(
                Draft(e, lt.code, start, stop, float(workdays), applied,
                      _decision(r, applied, start), _wish(r), r.choice(_REASONS[lt.code]))
            )  # fmt: skip
    return out


def _holiday_work(r: random.Random, e: Employee, end: datetime) -> list[tuple[datetime, float]]:
    """Field staff earn a CO day for a Sunday of restoration work."""
    out: set[datetime] = set()
    for year in range(max(FIRST_BALANCE_YEAR, e.joined.year), ist_date(end).year + 1):
        for _ in range(r.randint(1, 4)):
            day = date(year, 1, 1) + timedelta(days=r.randint(0, 364))
            day += timedelta(days=(6 - day.weekday()) % 7)
            moment = at(day, 20)
            employed = day > e.joined and (e.left is None or day < e.left)
            if employed and moment < end:
                out.add(moment)
    return [(m, 1.0) for m in sorted(out)]


def _co_drafts(
    r: random.Random, e: Employee, earned: Sequence[tuple[datetime, float]], reserved: set[date]
) -> list[Draft]:
    out: list[Draft] = []
    last = e.left - timedelta(days=1) if e.left else date.max
    for moment, _ in earned:
        if r.random() >= 0.75:
            continue
        day = ist_date(moment)
        window = _Window(day + timedelta(days=3), min(day + timedelta(days=80), last))
        placed = _place(r, window, 1, reserved)
        if placed is None:
            continue
        start, stop = placed
        applied = _applied(r, e, start, r.randint(1, 5))
        if applied is None or applied <= moment:
            continue
        out.append(
            Draft(e, HOLIDAY_WORK, start, stop, 1.0, applied, _decision(r, applied, start),
                  _wish(r), _REASONS[HOLIDAY_WORK][0])
        )  # fmt: skip
    return out


# ----------------------------------------------------------------------------- family events


def _age_ok(e: Employee, day: date) -> bool:
    return 21 <= (day - e.birth_date).days / 365.25 <= 40


def _maternity(
    r: random.Random, e: Employee, expected: date, child_order: int, applied_on: date | None = None
) -> Draft:
    ml = LEAVE["ML"]
    days = (
        ml.per_event_days if child_order <= ML_FULL_ENTITLEMENT_CHILDREN else ML_REDUCED_WEEKS * 7
    )
    start = expected - timedelta(days=r.randint(14, 42) if applied_on is None else 28)
    if applied_on is None:
        applied_on = max(start - timedelta(days=r.randint(20, 45)), e.joined + timedelta(days=1))
    applied = at(applied_on, r.randint(9, 17), r.randrange(0, 60, 5))
    decided = applied + timedelta(hours=r.randint(20, 60))
    worked = days_worked_before(e, expected) if e.employment == "contract" else None
    ok = worked is None or worked >= ML_QUALIFYING_DAYS
    return Draft(
        e, "ML", start, start + timedelta(days=days - 1), float(days), applied, decided,
        "approved" if ok else "rejected", _REASONS["ML"][0], expected, child_order, worked,
    )  # fmt: skip


def _pick_expected(r: random.Random, e: Employee, lo: date, hi: date) -> date | None:
    if hi < lo:
        return None
    day = lo + timedelta(days=r.randint(0, (hi - lo).days))
    return day if _age_ok(e, day) else None


def _contract_maternity(world: World, r: random.Random, women: list[Employee]) -> list[Draft]:
    """Two past cases and one live case that qualify; one recent joiner who does not (EX-01)."""
    today = world.now.date()
    out: list[Draft] = []
    pool = r.sample(women, len(women))
    newest = max(pool, key=lambda e: e.joined)
    pool.remove(newest)
    for e in pool:
        if len(out) == 2:
            break
        lo = max(date(2025, 4, 1), e.joined + timedelta(days=200))
        expected = _pick_expected(r, e, lo, today - timedelta(days=30))
        if expected is not None:
            out.append(_maternity(r, e, expected, r.randint(1, 2)))
    for e in pool:
        if e in {d.employee for d in out}:
            continue
        expected = today + timedelta(days=r.randint(35, 60))
        if e.joined <= expected - timedelta(days=200) and _age_ok(e, expected):
            out.append(_maternity(r, e, expected, 1, applied_on=today + timedelta(days=1)))
            break
    expected = newest.joined + timedelta(days=r.randint(55, 75))
    out.append(_maternity(r, newest, expected, 1))
    return out


def family_drafts(world: World) -> list[Draft]:
    """Maternity and paternity cases, chosen once for the whole staff."""
    r = world.rng(STREAM, "family")
    today = world.now.date()
    active = [e for e in world.staff if e.status == "active" and e.manager is not None]
    women = [e for e in active if e.gender == "F"]
    out = _contract_maternity(world, r, [e for e in women if e.employment == "contract"])
    regular = [e for e in women if e.employment == "regular"]
    orders = [1, 2, 3]
    for e in r.sample(regular, len(regular)):
        if not orders:
            break
        lo = max(date(2025, 3, 1), e.joined + timedelta(days=365))
        expected = _pick_expected(r, e, lo, today + timedelta(days=40))
        if expected is not None:
            out.append(_maternity(r, e, expected, orders.pop(0)))
    men = [e for e in active if e.gender == "M"]
    for e in r.sample(men, 4):
        born = date(2025, 2, 1) + timedelta(days=r.randint(0, (today - date(2025, 3, 1)).days))
        start = max(born + timedelta(days=r.randint(0, 120)), e.joined + timedelta(days=30))
        applied = at(start - timedelta(days=r.randint(1, 7)), r.randint(9, 17))
        days = LEAVE["PTL"].per_event_days
        out.append(
            Draft(e, "PTL", start, start + timedelta(days=days - 1), float(days), applied,
                  _decision(r, applied, start), "approved", _REASONS["PTL"][0], born)
        )  # fmt: skip
    return out


# ----------------------------------------------------------------------------- the book


def _decide(world: World, e: Employee, drafts: list[Draft], credits: list[Credit]) -> None:
    """Approve a wished-for approval only if the balance covers it at the moment of decision."""
    end = horizon(world)
    for lt in balance_types(e):
        mine = sorted((d for d in drafts if d.leave_code == lt.code), key=lambda d: d.decided_at)
        wanted = [d for d in mine if d.wish == "approved"]
        span = LedgerSpan(
            opening_2025(world, e, lt), max(FIRST_BALANCE_YEAR, e.joined.year),
            (e.left or ist_date(end)).year,
        )  # fmt: skip
        earned = [(c.credited_at, c.days) for c in credits if c.leave_code == lt.code]
        _, accepted = run_ledger(lt, span, earned, [(d.decided_at, d.days) for d in wanted])
        for d, ok in zip(wanted, accepted, strict=True):
            if not ok:
                d.wish = "rejected"


def _employee_leave(
    world: World, e: Employee, family: list[Draft]
) -> tuple[list[Draft], list[Credit]]:
    r = world.rng(STREAM, "leave", e.code)
    end = horizon(world)
    reserved: set[date] = set()
    for d in family:
        reserved.update(d.from_date + timedelta(days=k) for k in range(int(d.days)))
    credits: list[Credit] = []
    drafts = list(family)
    for lt in balance_types(e):
        if lt.code == HOLIDAY_WORK:
            earned, kind = _holiday_work(r, e, end), "holiday_work"
        else:
            earned, kind = accrual_credits(e, lt, end), "accrual"
        credits += [
            Credit(
                world.config.uid("hrms.leave_credit", f"{e.code}:{lt.code}:{m.isoformat()}"),
                e.code, lt.code, m, days, kind,
            )
            for m, days in earned
        ]  # fmt: skip
        if e.manager is None:
            continue
        if lt.code == HOLIDAY_WORK:
            drafts += _co_drafts(r, e, earned, reserved)
        else:
            drafts += _yearly_drafts(r, e, lt, reserved, end)
    if e.status == "suspended":
        drafts = [d for d in drafts if d.applied_at < world.now]
    drafts = [d for d in drafts if d.applied_at < end]
    _decide(world, e, drafts, credits)
    return drafts, credits


def leave_book(world: World) -> LeaveBook:
    """Every leave credit and application from 2025 to the end of the live feed."""
    family: dict[str, list[Draft]] = defaultdict(list)
    for d in family_drafts(world):
        family[d.employee.code].append(d)
    drafts: list[Draft] = []
    credits: list[Credit] = []
    openings: dict[tuple[str, str], float] = {}
    for e in world.staff:
        mine, earned = _employee_leave(world, e, family[e.code])
        drafts += mine
        credits += earned
        for lt in balance_types(e):
            openings[(e.code, lt.code)] = opening_2025(world, e, lt)
    drafts.sort(key=lambda d: (d.applied_at, d.employee.code, d.from_date, d.leave_code))
    per_year: dict[int, int] = defaultdict(int)
    apps: list[Application] = []
    for d in drafts:
        year = d.applied_at.astimezone(IST).year
        per_year[year] += 1
        number = f"LV{year}-{per_year[year]:05d}"
        approver = d.employee.manager
        if approver is None:
            raise ValueError("an application needs an approver")
        apps.append(
            Application(
                world.config.uid("hrms.leave_application", number), number, d.employee.code,
                d.leave_code, d.from_date, d.to_date, d.days, d.wish, d.applied_at, d.decided_at,
                approver, d.reason, d.event_date, d.child_order, d.qualifying_days_worked,
            )
        )  # fmt: skip
    return LeaveBook(tuple(apps), tuple(credits), openings)


def balances_at(world: World, book: LeaveBook, until: datetime) -> list[Balance]:
    """Balance rows per employee, year and leave type as of ``until`` (2025 to until's year)."""
    credits: dict[tuple[str, str], list[tuple[datetime, float]]] = defaultdict(list)
    for c in book.credits:
        credits[(c.employee_code, c.leave_code)].append((c.credited_at, c.days))
    debits: dict[tuple[str, str], list[tuple[datetime, float]]] = defaultdict(list)
    for a in sorted(book.applications, key=lambda a: a.decided_at):
        if a.final_status == "approved" and a.decided_at < until:
            debits[(a.employee_code, a.leave_code)].append((a.decided_at, a.days))
    out: list[Balance] = []
    for e in world.staff:
        if at(e.joined) >= until:
            continue
        gone = left_at(e)
        last = e.left.year if e.left and gone and gone < until else until.astimezone(IST).year
        span_first = max(FIRST_BALANCE_YEAR, e.joined.year)
        for lt in balance_types(e):
            key = (e.code, lt.code)
            span = LedgerSpan(book.openings[key], span_first, last)
            years, accepted = run_ledger(lt, span, credits[key], debits[key], until)
            if not all(accepted):
                raise ValueError(f"an approved application exceeds the balance: {key}")
            out += [
                Balance(e.code, y, lt.code, row.opening, row.accrued, row.availed, row.lapsed,
                        row.closing, until)
                for y, row in sorted(years.items())
            ]  # fmt: skip
    return out
