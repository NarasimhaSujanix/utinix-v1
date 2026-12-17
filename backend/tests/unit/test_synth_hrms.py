"""Unit tests for the HRMS row builders and the identity sync plan. No database, no network."""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from datetime import date, timedelta

import pytest

from utinix_synth.hrms import model, sync, writer
from utinix_synth.world import World, WorldConfig, build_world
from utinix_synth.world.config import IST
from utinix_synth.world.facts import LEAVE_TYPES


@pytest.fixture(scope="module")
def world() -> World:
    return build_world(WorldConfig(consumers=800))


@pytest.fixture(scope="module")
def book(world: World) -> model.LeaveBook:
    return model.leave_book(world)


def _directory(world: World) -> list[sync.DirectoryEntry]:
    """What api.employee_directory returns, for the columns the sync selects."""
    return [
        sync.DirectoryEntry(
            r.code, f"{r.given_name} {r.surname}", r.department_code, r.grade_code, r.status,
            r.official_email,
        )
        for r in model.employee_records(world, world.now)
    ]  # fmt: skip


def _hrms_departments(world: World) -> list[sync.HrmsDepartment]:
    return [sync.HrmsDepartment(d.code, d.name, d.head_code) for d in model.departments(world)]


def test_rows_are_deterministic(world: World, book: model.LeaveBook) -> None:
    again = model.leave_book(world)
    assert again.applications == book.applications
    assert again.credits == book.credits
    assert model.balances_at(world, again, world.now) == model.balances_at(world, book, world.now)
    assert model.employee_records(world, world.now) == model.employee_records(world, world.now)
    assert model.job_history(world, world.now) == model.job_history(world, world.now)
    assert len({a.id for a in book.applications}) == len(book.applications)


def test_contract_staff_never_get_el(world: World, book: model.LeaveBook) -> None:
    contract = {e.code for e in world.staff if e.employment == "contract"}
    assert contract
    assert not any(a.leave_code == "EL" and a.employee_code in contract for a in book.applications)
    balances = model.balances_at(world, book, world.now)
    assert not any(b.leave_code == "EL" and b.employee_code in contract for b in balances)
    allowed = {lt.code for lt in LEAVE_TYPES if lt.contract}
    used = {a.leave_code for a in book.applications if a.employee_code in contract}
    assert used <= allowed


@pytest.mark.parametrize("offset_days", [-500, -200, 0, 2, 40, 74])
def test_balances_never_negative(world: World, book: model.LeaveBook, offset_days: int) -> None:
    until = world.now + timedelta(days=offset_days)
    balances = model.balances_at(world, book, until)
    assert balances
    for b in balances:
        assert min(b.opening, b.accrued, b.availed, b.lapsed, b.closing) >= 0
        assert b.closing == pytest.approx(b.opening + b.accrued - b.availed - b.lapsed)
        cap = model.LEAVE[b.leave_code].max_accumulation
        assert cap is None or b.closing <= cap


def test_balances_cover_approved_leave(world: World, book: model.LeaveBook) -> None:
    balances = model.balances_at(world, book, world.now)
    years = {b.year for b in balances}
    assert years == {2025, 2026}
    used: dict[tuple[str, str, int], float] = defaultdict(float)
    for a in book.applications:
        if (
            a.final_status == "approved"
            and a.decided_at < world.now
            and a.leave_code in {b.leave_code for b in balances}
        ):
            used[(a.employee_code, a.leave_code, a.decided_at.astimezone(IST).year)] += a.days
    rows = {(b.employee_code, b.leave_code, b.year): b for b in balances}
    for key, days in used.items():
        assert rows[key].availed == pytest.approx(days)
    by_key = {(b.employee_code, b.leave_code, b.year): b for b in balances}
    for (code, leave, year), b in by_key.items():
        prev = by_key.get((code, leave, year - 1))
        assert prev is None or prev.closing == pytest.approx(b.opening)


def test_el_accrues_two_and_a_half_days_a_month(world: World, book: model.LeaveBook) -> None:
    long_serving = next(
        e for e in world.staff if e.employment == "regular" and e.joined.year < 2020 and not e.left
    )
    rows = [
        b
        for b in model.balances_at(world, book, world.now)
        if b.employee_code == long_serving.code and b.leave_code == "EL"
    ]
    assert {b.year: b.accrued for b in rows} == {2025: 30.0, 2026: 30.0}


def test_maternity_rule(world: World, book: model.LeaveBook) -> None:
    ml = [a for a in book.applications if a.leave_code == "ML"]
    contract_ok = [
        a
        for a in ml
        if world.employee(a.employee_code).employment == "contract" and a.final_status == "approved"
    ]
    assert len(contract_ok) >= 2
    assert any(a.final_status == "rejected" for a in ml)
    for a in ml:
        e = world.employee(a.employee_code)
        assert e.gender == "F"
        assert a.event_date is not None
        assert a.child_order is not None
        full = a.child_order <= model.ML_FULL_ENTITLEMENT_CHILDREN
        assert a.days == (model.LEAVE["ML"].per_event_days if full else model.ML_REDUCED_WEEKS * 7)
        if e.employment == "contract":
            worked = model.days_worked_before(e, a.event_date)
            assert a.qualifying_days_worked == worked
            qualifies = worked >= model.ML_QUALIFYING_DAYS
            assert (a.final_status == "approved") == qualifies
        else:
            assert a.qualifying_days_worked is None
            assert a.final_status == "approved"


def test_paternity_rule(world: World, book: model.LeaveBook) -> None:
    ptl = [a for a in book.applications if a.leave_code == "PTL"]
    assert ptl
    for a in ptl:
        assert world.employee(a.employee_code).gender == "M"
        assert a.event_date is not None
        assert a.event_date <= a.from_date <= a.event_date + timedelta(days=183)
        assert a.days <= model.LEAVE["PTL"].per_event_days


def test_numeric_rules_match_the_leave_notes() -> None:
    ml, el, cl, co = (model.LEAVE[c] for c in ("ML", "EL", "CL", "CO"))
    assert f"{ml.per_event_days // 7} weeks for the first two children" in ml.note
    assert f"{model.ML_REDUCED_WEEKS} weeks from the third" in ml.note
    assert f"{model.ML_QUALIFYING_DAYS} days of work" in ml.note
    assert f"{model.ML_QUALIFYING_WINDOW_MONTHS} months" in ml.note
    assert f"{el.days_per_year / 12:g} days a month" in el.note
    assert f"not more than {model.CL_MAX_DAYS_AT_A_TIME} days" in cl.note
    assert f"within {model.CO_VALID_DAYS} days" in co.note
    assert f"Within {model.PTL_WITHIN_MONTHS} months" in model.LEAVE["PTL"].note
    assert {lt.code for lt in LEAVE_TYPES if lt.days_per_year > 0} == set(model.ACCRUAL)


def test_applications_are_consistent(world: World, book: model.LeaveBook) -> None:
    taken: dict[str, set[date]] = defaultdict(set)
    for a in book.applications:
        e = world.employee(a.employee_code)
        assert a.approver_code == e.manager != e.code
        assert a.applied_at < a.decided_at
        assert e.joined <= a.from_date <= a.to_date
        assert e.left is None or a.to_date < e.left
        if a.leave_code == "CL":
            assert a.days <= model.CL_MAX_DAYS_AT_A_TIME
        if a.final_status == "approved":
            span = {
                a.from_date + timedelta(days=k) for k in range((a.to_date - a.from_date).days + 1)
            }
            assert not span & taken[a.employee_code]
            taken[a.employee_code] |= span
    live = [a for a in book.applications if a.applied_at >= world.now]
    assert live
    assert all(a.status_at(world.now) == "applied" for a in live)


def test_job_history_ends_at_current_posting(world: World) -> None:
    postings: dict[str, list[model.Posting]] = defaultdict(list)
    for p in model.job_history(world, world.now):
        postings[p.employee_code].append(p)
    designation = {d.title: d.code for d in model.designations(world)}
    rank = {d.code: model.grade_rank(d.grade_code) for d in model.designations(world)}
    for e in world.staff:
        mine = postings[e.code]
        assert mine[0].event == "joined"
        assert mine[0].effective_from == e.joined
        assert mine[-1].designation_code == designation[e.designation]
        assert mine[-1].office_code == e.office
        for prev, nxt in itertools.pairwise(mine):
            assert prev.effective_to == nxt.effective_from - timedelta(days=1)
            promoted = rank[nxt.designation_code] > rank[prev.designation_code]
            assert promoted == (nxt.event == "promotion")


def test_api_views_omit_personal_data() -> None:
    views = writer.VIEWS.lower()
    for column in ("aadhaar", "birth_date", "personal_mobile", "home_address", "reason", "gender"):
        assert column not in views
    assert not set(writer.DIRECTORY_COLUMNS) & set(writer.RAW_ONLY)
    assert not set(writer.APPLICATION_COLUMNS) & set(writer.RAW_ONLY)
    assert set(sync.DIRECTORY_COLUMNS) <= set(writer.DIRECTORY_COLUMNS)


def test_sync_copies_no_personal_data(world: World) -> None:
    plan = sync.plan_identity(_hrms_departments(world), _directory(world))
    text = repr(plan)
    records = model.employee_records(world, world.now)
    for r in records:
        for secret in (r.aadhaar, r.personal_mobile, r.home_address, r.birth_date.isoformat()):
            assert secret not in text
    assert not re.search(r"9999\d{8}", text)


def test_sync_groups_and_roles(world: World) -> None:
    plan = sync.plan_identity(_hrms_departments(world), _directory(world))
    members: dict[str, set[str]] = defaultdict(set)
    for group, code in plan.memberships:
        members[code].add(group)
    for e in world.staff:
        assert members[e.code] == (set() if e.status == "left" else set(e.groups))
    heads = set(model.department_heads(world).values())
    owners = {c for c, r in plan.roles if r == "knowledge_owner"}
    assert owners == {c for c in heads if world.employee(c).status == "active"}
    admins = {c for c, r in plan.roles if r == "platform_admin"}
    assert admins
    for code in admins:
        e = world.employee(code)
        assert (e.department, e.status) == ("IT", "active")
    assert {r for _, r in plan.roles} <= set(sync.SYNC_ROLES)
    assert all("," not in g for g in plan.groups)


def test_left_staff_lose_memberships(world: World) -> None:
    directory = _directory(world)
    someone = next(u for u in directory if u.status == "active" and u.department_code == "OM")
    gone = [
        sync.DirectoryEntry(*(u.code, u.display_name, u.department_code, u.grade_code, "left",
                              u.official_email))
        if u.code == someone.code else u
        for u in directory
    ]  # fmt: skip
    plan = sync.plan_identity(_hrms_departments(world), gone)
    assert not any(code == someone.code for _, code in plan.memberships)
