"""The synthetic world: deterministic, internally consistent, and its planted facts are there."""

from __future__ import annotations

from datetime import date

import pytest

from utinix_synth.world import WorldConfig, build_world, ids
from utinix_synth.world.geography import HIGH_LOSS_FEEDER
from utinix_synth.world.history import OCR_DIP_MONTH, add_months
from utinix_synth.world.tariff import ORDER_2025, ORDER_2026, charges, energy_charge, order_for

SMALL = WorldConfig(consumers=800)


def test_same_seed_same_world() -> None:
    a, b = build_world(SMALL), build_world(WorldConfig(consumers=800))
    assert a.consumers == b.consumers
    assert a.staff == b.staff
    assert a.history(a.consumers[5]) == b.history(b.consumers[5])


def test_another_seed_another_world() -> None:
    a, b = build_world(SMALL), build_world(WorldConfig(consumers=800, seed=7))
    assert [c.name for c in a.consumers[:20]] != [c.name for c in b.consumers[:20]]


def test_identifiers_follow_synthetic_patterns() -> None:
    world = build_world(SMALL)
    for e in world.staff:
        assert ids.verhoeff_ok(e.aadhaar)
        assert e.aadhaar.startswith(ids.AADHAAR_PREFIX)
        assert e.mobile.startswith(ids.MOBILE_PREFIX)
    numbers = [c.number for c in world.consumers]
    assert len(set(numbers)) == len(numbers)
    mobiles = [c.mobile for c in world.consumers if c.mobile] + [e.mobile for e in world.staff]
    assert len(set(mobiles)) == len(mobiles)
    assert all(c.aadhaar_ref.startswith("AREF") for c in world.consumers)


def test_verhoeff_catches_a_typo() -> None:
    good = ids.aadhaar(123)
    bad = good[:-2] + str((int(good[-2]) + 1) % 10) + good[-1]
    assert ids.verhoeff_ok(good)
    assert not ids.verhoeff_ok(bad)


def test_two_hundred_staff_and_every_route_has_an_active_reader() -> None:
    world = build_world(SMALL)
    assert len(world.staff) == SMALL.staff
    active_readers = {e.code for e in world.staff if e.status == "active"}
    assert all(r.reader in active_readers for r in world.routes)
    for c in world.consumers:
        assert (c.route is None) == (c.meter_type == "smart")


def test_tariff_orders_switch_on_their_effective_date() -> None:
    assert order_for(date(2026, 3, 1)) is ORDER_2025
    assert order_for(date(2026, 4, 1)) is ORDER_2026


def test_domestic_slabs() -> None:
    # 250 units: 50 at the first slab, 150 at the second, 50 at the third.
    s = ORDER_2026.rates["DOM"].slabs
    expected = 50 * s[0].paise_per_kwh + 150 * s[1].paise_per_kwh + 50 * s[2].paise_per_kwh
    assert energy_charge(ORDER_2026, "DOM", 250) == expected


def test_kutir_jyoti_flat_fee_covers_thirty_units() -> None:
    flat = ORDER_2026.rates["KJ"].kj_monthly_paise
    assert energy_charge(ORDER_2026, "KJ", 30) == flat
    assert energy_charge(ORDER_2026, "KJ", 31) > flat


def test_bill_arithmetic_holds_every_month() -> None:
    world = build_world(SMALL)
    for consumer in world.consumers[:200]:
        for month in world.history(consumer):
            bill = month.bill
            assert bill.payable == bill.arrears + bill.current + bill.dps - bill.rebate
            assert bill.dps >= 0
            assert bill.rebate >= 0
            order = order_for(month.month)
            assert bill.tariff == order.code
            ch = charges(order, consumer.category, bill.billed_kwh, consumer.load_kw,
                         consumer.meter_type)  # fmt: skip
            assert bill.current == ch.total


def test_readings_and_bills_tell_one_story() -> None:
    """A good reading after average bills carries the catch-up; registers only go up."""
    world = build_world(SMALL)
    for consumer in world.consumers[:300]:
        provisional = 0
        for month in world.history(consumer):
            r = month.reading
            if r.status == "OK":
                assert r.register_curr is not None
                assert r.register_curr >= r.register_prev
                billed = r.register_curr - r.register_prev - provisional
                assert month.bill.billed_kwh == max(0, billed)
                assert month.bill.basis == ("adjustment" if provisional else "actual")
                provisional = 0
            else:
                assert month.bill.basis == "average"
                provisional += month.bill.billed_kwh


def test_planted_high_loss_feeder_exists() -> None:
    world = build_world(SMALL)
    feeder = next(f for f in world.network.feeders if f.code == HIGH_LOSS_FEEDER)
    others = [f.theft_loss for f in world.network.feeders if f.code != HIGH_LOSS_FEEDER]
    assert feeder.theft_loss > max(others)


def test_planted_ocr_dip_in_july_2026() -> None:
    world = build_world(WorldConfig(consumers=3000))
    hits: dict[bool, list[bool]] = {True: [], False: []}
    for consumer in world.consumers:
        if consumer.route is None:
            continue
        for month in world.history(consumer):
            r = month.reading
            if r.status == "OK" and r.ocr_value is not None:
                dip = add_months(month.month, 1) == OCR_DIP_MONTH
                hits[dip].append(r.ocr_value == r.register_curr)
    july = sum(hits[True]) / len(hits[True])
    usual = sum(hits[False]) / len(hits[False])
    assert july < usual - 0.05


def test_planted_late_routes_in_d3() -> None:
    world = build_world(SMALL)
    last = world.config.months - 1
    late = {
        div: sum(
            world.route_delay(r.code, m) > 0
            for r in world.routes
            for m in range(last - 3, last + 1)
            if r.division == div
        )
        / max(1, 4 * sum(r.division == div for r in world.routes))
        for div in ("D1", "D3")
    }
    assert late["D3"] > late["D1"] + 0.15


@pytest.mark.parametrize("index", [0, 399, 799])
def test_payments_never_exceed_what_was_payable(index: int) -> None:
    world = build_world(SMALL)
    for month in world.history(world.consumers[index]):
        paid = sum(p.amount for p in month.payments)
        assert paid <= max(0, month.bill.payable)


def test_bill_and_receipt_numbers_are_unique() -> None:
    """A reading that runs late into the next month must not reuse the next bill's number."""
    world = build_world(WorldConfig(consumers=3000))
    bills: list[str] = []
    receipts: list[str] = []
    for _, months in world.histories():
        bills += [m.bill.number for m in months]
        receipts += [p.receipt for m in months for p in m.payments]
    assert len(set(bills)) == len(bills)
    assert len(set(receipts)) == len(receipts)
