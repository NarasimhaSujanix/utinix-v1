"""Billing replica row builders: pure, deterministic, no database."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

from utinix_synth.billing import rows, rules, schema, texts
from utinix_synth.billing.entities import changed_in
from utinix_synth.world import World, WorldConfig, build_world, facts, ids
from utinix_synth.world.geography import HIGH_LOSS_FEEDER


@pytest.fixture(scope="module")
def world() -> World:
    return build_world(WorldConfig(consumers=800))


@pytest.fixture(scope="module")
def scan(world: World) -> rows.Scan:
    return rows.scan(world, world.now, None, None)


def test_rows_match_their_tables(world: World, scan: rows.Scan) -> None:
    c, months = next(world.histories())
    assert len(rows.bill_row(c, months[0])) == len(schema.BILLS.columns)
    assert len(rows.consumer_row(world, c)) == len(schema.CONSUMERS.columns)
    assert len(rows.meter_row(c)) == len(schema.METERS.columns)
    assert len(rows.deposit_row(c)) == len(schema.SECURITY_DEPOSITS.columns)
    at = world.now
    assert len(rows.applications(world)[0].row(at)) == len(schema.APPLICATIONS.columns)
    assert len(rows.complaints(world)[0].row(at)) == len(schema.COMPLAINTS.columns)
    incident = rows.incidents(world)[0]
    assert len(incident.row(at)) == len(schema.INCIDENTS.columns)
    assert len(incident.note_rows()[0][1]) == len(schema.WORK_NOTES.columns)
    assert len(scan.notices[0].row(at)) == len(schema.NOTICES.columns)
    assert len(scan.cases[0].row(at)) == len(schema.VIGILANCE.columns)
    assert len(scan.feeder_rows(world)[0][1]) == len(schema.FEEDER_ENERGY.columns)
    for name, data in {**rows.network_rows(world), **rows.tariff_rows(),
                       **rows.procurement_rows()}.items():  # fmt: skip
        table = next(t for t in schema.TABLES if t.name == name)
        assert all(len(r) == len(table.columns) for r in data), name


def test_every_foreign_key_names_real_columns() -> None:
    for fk in schema.FOREIGN_KEYS:
        assert set(fk.cols) <= set(fk.table.columns), fk.label
        assert set(fk.ref_cols) <= set(fk.ref.columns), fk.label
        assert len(fk.cols) == len(fk.ref_cols), fk.label


def test_derived_records_are_deterministic(world: World) -> None:
    fresh = build_world(WorldConfig(consumers=800, seed=world.config.seed))
    assert rows.complaints.__wrapped__(fresh) == rows.complaints(world)
    assert rows.incidents.__wrapped__(fresh) == rows.incidents(world)
    assert rows.applications.__wrapped__(fresh) == rows.applications(world)
    assert rows.sla_rows(fresh) == rows.sla_rows(world)
    other = build_world(WorldConfig(consumers=800, seed=world.config.seed + 1))
    assert rows.complaints(other) != rows.complaints(world)


def test_bill_rows_carry_the_bill_arithmetic(world: World) -> None:
    for k, (c, months) in enumerate(world.histories()):
        for cm in months:
            r = rows.bill_row(c, cm)
            energy, fixed, duty, rent, arrears, dps, rebate, payable = (
                int(str(v)) for v in r[11:19]
            )
            assert payable == arrears + energy + fixed + duty + rent + dps - rebate
            assert r[2] == cm.bill.number
        if k > 100:
            break


def test_scan_splits_events_at_the_cutoff(world: World) -> None:
    seen: list[tuple[object, ...]] = []
    result = rows.scan(world, world.now, seen.append, None)
    assert seen
    assert all(t >= world.now for t, _ in result.later_bills)
    assert all(t >= world.now for t, _ in result.later_payments)
    total = sum(len(m) for _, m in world.histories())
    assert len(seen) + len(result.later_bills) == total


def test_masking_hides_aadhaar_and_phone_inside_text() -> None:
    aadhaar = ids.aadhaar(700_001)
    assert ids.verhoeff_ok(aadhaar)
    phone = ids.mobile(1234)
    spaced = f"{aadhaar[:4]} {aadhaar[4:8]} {aadhaar[8:]}"
    for text in (
        f"My Aadhaar number is {aadhaar} and mobile {phone}.",
        f"ମୋର ଆଧାର ନମ୍ବର {spaced}, ମୋବାଇଲ {phone}।",
        f"मुझे +91 {phone} पर फोन करें।",
    ):
        assert rules.has_leak(text)
        masked = rules.mask_text(text)
        assert not rules.has_leak(masked)
        assert aadhaar[-4:] not in masked or "XXXX-XXXX-" + aadhaar[-4:] in masked
    assert rules.mask_text(f"Aadhaar {aadhaar}") == f"Aadhaar XXXX-XXXX-{aadhaar[-4:]}"
    assert rules.mask_text(f"call {phone}") == f"call XXXXXX{phone[-4:]}"
    assert rules.mask_mobile(phone) == "XXXXXX" + phone[-4:]
    assert rules.mask_mobile(None) is None
    assert rules.mask_aadhaar(spaced) == "XXXX-XXXX-" + aadhaar[-4:]


def test_mask_patterns_are_portable_to_postgres() -> None:
    """The view uses the same expressions; Postgres ARE has no \\d or \\b semantics we rely on."""
    for pattern in (rules.AADHAAR_PATTERN, rules.PHONE_PATTERN):
        assert "\\d" not in pattern
        assert "\\b" not in pattern
        re.compile(pattern)


def test_some_complaints_carry_synthetic_pii(world: World) -> None:
    all_ = rows.complaints(world)
    leaking = [c for c in all_ if rules.has_leak(c.description)]
    assert leaking, "EX-19 needs complaint texts with typed Aadhaar or phone numbers"
    assert len(leaking) < len(all_) * 0.15
    for c in leaking:
        assert not rules.has_leak(rules.mask_text(c.description))
    found = re.findall(rules.LEAK_AADHAAR, " ".join(c.description for c in all_))
    numbers = [n.replace(" ", "") for n in found]
    assert numbers
    assert all(ids.verhoeff_ok(n) for n in numbers)
    assert all(int(n[4:11]) >= 700_000 for n in numbers)


def test_complaints_follow_language_and_season(world: World) -> None:
    all_ = rows.complaints(world)
    by_number = {c.number: c for c in world.consumers}
    for comp in all_:
        if comp.consumer_number:
            lang = by_number[comp.consumer_number].language
            assert comp.language == texts.complaint_language(lang)
        assert comp.registered_at <= comp.assigned_at <= comp.in_progress_at
        assert comp.in_progress_at <= comp.resolved_at <= comp.closed_at
    summer = rows.type_weights(5)
    winter = rows.type_weights(1)
    k = texts.COMPLAINT_TYPES.index("no_supply")
    assert summer[k] / sum(summer) > winter[k] / sum(winter)


def test_lifecycle_rows_change_only_at_their_times(world: World) -> None:
    comp = rows.complaints(world)[0]
    assert comp.row(comp.registered_at)[9] == "registered"
    assert comp.row(comp.closed_at)[9] == "closed"
    assert changed_in(comp, comp.resolved_at, comp.resolved_at + timedelta(seconds=1))
    late = comp.closed_at + timedelta(days=1)
    assert not changed_in(comp, late, late + timedelta(days=1))


def test_planted_tickets(world: World) -> None:
    by_number = {i.number: i for i in rows.incidents(world)}
    ex12 = by_number[facts.TICKET_EX12]
    assert ex12.title == "Spot-billing handheld not syncing readings"
    assert ex12.raised_from == "D1S2E1"
    assert ex12.status(world.now) == "in_progress"
    assert ex12.row(world.now)[7] is not None  # assigned
    assert sum(n.at < world.now for n in ex12.notes) >= 3
    ex38 = by_number[facts.TICKET_EX38]
    assert ex38.category == "vpn"
    assert ex38.status(world.now) == "awaiting_approval"
    assert ex38.approval_from is not None
    ordered = sorted(rows.incidents(world), key=lambda i: i.created_at)
    numbers = [int(i.number.split("-")[1]) for i in ordered]
    assert len(set(numbers)) == len(numbers)
    assert numbers == sorted(numbers)


def test_new_connection_timelines(world: World) -> None:
    apps = rows.applications(world)
    assert apps
    breaches = 0
    for a in apps:
        c = next(c for c in world.consumers if c.number == a.consumer_number)
        gap = (c.connected - a.applied_at.date()).days
        assert 5 <= gap <= 40
        if a.needs_extension:
            assert a.estimate_paid_at is not None
            assert a.estimate_issued_at is not None
            assert a.applied_at.date() < a.estimate_issued_at.date() <= a.estimate_paid_at.date()
            assert a.due_by == a.estimate_paid_at.date() + timedelta(
                days=facts.NEW_CONNECTION_DAYS_WITH_EXTENSION
            )
        else:
            assert a.due_by == a.applied_at.date() + timedelta(
                days=facts.NEW_CONNECTION_DAYS_NO_EXTENSION
            )
        breaches += c.connected > a.due_by
    assert 0 < breaches < len(apps) * 0.2
    pending = [a for a in apps if a.released_at >= world.now]
    for a in pending:
        if a.applied_at < world.now:
            assert a.row(world.now)[12] is None  # no consumer number until released


def test_disconnection_notices_follow_the_rule(world: World, scan: rows.Scan) -> None:
    assert scan.notices
    for n in scan.notices:
        assert n.amount_due > 0
        assert n.expires_on == n.issued_at.date() + timedelta(days=facts.DISCONNECTION_NOTICE_DAYS)
        assert n.settled_at is None or n.issued_at <= n.settled_at < n.expired_at


def test_vigilance_assessment(world: World, scan: rows.Scan) -> None:
    assert scan.cases
    for v in scan.cases:
        assert v.assessment == facts.THEFT_ASSESSMENT_MULTIPLE * v.assessed_energy_charge
        assert 0 < v.tamper_months <= facts.THEFT_ASSESSMENT_MAX_MONTHS
        assert v.objection_deadline == v.served_at.date() + timedelta(
            days=facts.THEFT_OBJECTION_DAYS
        )
        assert v.inspected_at < v.served_at < v.final_at


def test_feeder_energy_input_and_planted_loss(world: World, scan: rows.Scan) -> None:
    feeders = {f.code: f for f in world.network.feeders}
    for (code, _), (true, _, _, _) in scan.feeder.items():
        f = feeders[code]
        assert rules.input_kwh(true, f.technical_loss, f.theft_loss) >= true
    planted = feeders[HIGH_LOSS_FEEDER]
    assert planted.theft_loss > max(f.theft_loss for f in feeders.values() if f is not planted)


def test_atc_formula() -> None:
    assert rules.atc_loss(1000, 800, 100, 90) == pytest.approx(0.28)
    assert rules.atc_loss(1000, 1000, 100, 100) == pytest.approx(0.0)
    assert rules.atc_loss(0, 0, 0, 0) == 0.0
    assert rules.input_kwh(780, 0.12, 0.10) == 1000


def test_liquidated_damages() -> None:
    due = facts.PO_DELIVERY_DUE
    unit = rows.awarded_bid().price_per_unit_paise
    assert rules.weeks_late(due, due) == 0
    assert rules.weeks_late(due, due + timedelta(days=1)) == 1
    assert rules.weeks_late(due, due + timedelta(days=46)) == 7
    assert rules.liquidated_damages(50 * unit, due, due + timedelta(days=1)) == round(
        50 * unit * facts.PO_LD_PCT_PER_WEEK / 100
    )
    assert rules.ld_pct(due, due + timedelta(days=400)) == facts.PO_LD_MAX_PCT


def test_deliveries_follow_trueread(world: World) -> None:
    deliveries = rows.delivery_rows(world)
    assert sum(int(str(r[3])) for _, r in deliveries) == facts.PO_DELIVERED_BY_NOW
    assert all(t.date() > facts.PO_DATE for t, _ in deliveries)
    assert all(t < world.now for t, _ in deliveries)


def test_sla_penalty_is_capped(world: World) -> None:
    assert rules.sla_penalty_pct(4) == pytest.approx(4 * facts.SLA_PENALTY_PCT_PER_HOUR)
    assert rules.sla_penalty_pct(1000) == facts.SLA_PENALTY_MAX_PCT
    assert (
        rules.sla_penalty(1000) == facts.SLA_QUARTERLY_FEE_PAISE * facts.SLA_PENALTY_MAX_PCT / 100
    )
    reports = rows.sla_rows(world)
    bad = next(r for _, r in reports if r[1] == rows.SLA_BAD_MONTH)
    assert float(str(bad[3])) < facts.SLA_UPTIME_PCT
    assert all(t > rules.at(date(2026, 4, 30)) for t, _ in reports)
