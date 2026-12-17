"""TrueRead row builders: pure, deterministic, and faithful to the world's histories.

No database here: the writer's SQL side is checked by ``writer.check()`` against a real server.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

import pytest

from utinix_synth.trueread import rows, schema
from utinix_synth.trueread.rows import ReadingRow, ReviewRow
from utinix_synth.world import World, WorldConfig, build_world, facts
from utinix_synth.world.config import IST
from utinix_synth.world.history import OCR_DIP_MONTH

Story = tuple[list[ReadingRow], list[ReviewRow]]


@pytest.fixture(scope="module")
def world() -> World:
    return build_world(WorldConfig(consumers=800))


def _story(world: World) -> Story:
    plans = {r.code: rows.cycle_plans(world, r) for r in world.routes}
    readers = {r.code: r.reader for r in world.routes}
    reviewers = rows.Reviewers(rows.supervisors(world))
    readings: list[ReadingRow] = []
    reviews: list[ReviewRow] = []
    for c in rows.routed(world):
        assert c.route is not None
        rs, qs = rows.consumer_rows(
            world,
            c,
            world.history(c),
            plans=plans[c.route],
            reader_code=readers[c.route],
            reviewers=reviewers,
        )
        readings += rs
        reviews += qs
    return readings, reviews


@pytest.fixture(scope="module")
def story(world: World) -> Story:
    return _story(world)


def test_rows_are_deterministic(world: World, story: Story) -> None:
    again = _story(build_world(WorldConfig(consumers=800)))
    assert again == story
    assert story[0], "the small world must still have route readings"


def test_one_reading_per_meter_per_month(story: Story) -> None:
    readings, _ = story
    keys = [(r.meter_serial, r.reading_month) for r in readings]
    assert len(keys) == len(set(keys))
    assert len({r.reading_id for r in readings}) == len(readings)


def test_ocr_model_by_date() -> None:
    assert rows.ocr_model_for(date(2026, 6, 30)) == facts.OCR_MODEL_BEFORE
    assert rows.ocr_model_for(date(2026, 7, 1)) == facts.OCR_MODEL_AFTER
    assert rows.ocr_model_for(facts.OCR_MODEL_FIX_DATE - timedelta(days=1)) == (
        facts.OCR_MODEL_AFTER
    )
    assert rows.ocr_model_for(facts.OCR_MODEL_FIX_DATE) == facts.OCR_MODEL_FIX


def test_reading_rows_carry_the_model_that_ran(story: Story) -> None:
    for r in story[0]:
        if r.ocr_value is None:
            assert r.ocr_model is None
        else:
            assert r.taken_at is not None
            assert r.ocr_model == rows.ocr_model_for(r.taken_at.date())


def test_consumption_equals_history_and_billing(world: World) -> None:
    plans = {r.code: rows.cycle_plans(world, r) for r in world.routes}
    reviewers = rows.Reviewers(rows.supervisors(world))
    checked = 0
    for c in rows.routed(world)[:300]:
        assert c.route is not None
        history = world.history(c)
        readings, _ = rows.consumer_rows(
            world, c, history, plans=plans[c.route], reader_code="", reviewers=reviewers
        )
        for cm, r in zip(history, readings, strict=True):
            assert r.status == cm.reading.status
            assert r.taken_at == cm.reading.taken
            assert r.photo_key == cm.reading.photo_key
            if r.status == "OK":
                curr = cm.reading.register_curr
                assert curr is not None
                assert r.accepted_value == curr
                assert r.consumption == curr - cm.reading.register_prev >= 0
                if cm.bill.basis == "actual":
                    assert r.consumption == cm.bill.billed_kwh
                    checked += 1
            else:
                assert r.consumption is None
                assert r.accepted_value is None
    assert checked > 1000


def test_every_doubtful_reading_is_reviewed(story: Story) -> None:
    readings, reviews = story
    reviewed = {q.reading_id: q for q in reviews}
    for r in readings:
        doubtful = r.status == "OK" and (
            (r.ocr_confidence or 1.0) < facts.OCR_REVIEW_BELOW_CONFIDENCE
            or r.reader_entry != r.ocr_value
        )
        assert r.needs_review == doubtful
        if doubtful:
            assert reviewed[r.reading_id].reason != "qc_sample"
        elif r.reading_id in reviewed:
            assert reviewed[r.reading_id].reason == "qc_sample"


def test_qc_sample_rate(story: Story) -> None:
    readings, reviews = story
    eligible = [r for r in readings if r.status == "OK" and not r.needs_review]
    sampled = sum(1 for q in reviews if q.reason == "qc_sample")
    assert sampled / len(eligible) == pytest.approx(facts.QC_SAMPLE_PCT / 100, abs=0.01)


def test_review_outcomes_judged_against_accepted_value(world: World, story: Story) -> None:
    readings, reviews = story
    by_id = {r.reading_id: r for r in readings}
    codes = {e.code for e in rows.supervisors(world)}
    for q in reviews:
        r = by_id[q.reading_id]
        assert q.reviewer_code in codes
        assert q.reviewed_at is not None
        assert q.queued_at == r.recorded_at < q.reviewed_at <= q.queued_at + rows.MAX_REVIEW_LAG
        if q.outcome == "ocr_correct":
            assert r.ocr_value == r.accepted_value
        elif q.outcome == "reader_correct":
            assert r.reader_entry == r.accepted_value != r.ocr_value
        elif q.outcome == "both_wrong":
            assert r.accepted_value not in (r.reader_entry, r.ocr_value)
        else:
            assert q.outcome == "photo_unreadable"
            assert r.ocr_value != r.accepted_value


def test_review_is_pending_until_reviewed(story: Story) -> None:
    q = story[1][0]
    assert q.reviewed_at is not None
    pending = rows.review_as_of(q, q.reviewed_at)
    assert (pending.status, pending.outcome, pending.reviewer_code) == ("pending", None, None)
    assert rows.review_as_of(q, q.reviewed_at + timedelta(seconds=1)) == q


def test_ocr_dip_in_july_2026(story: Story) -> None:
    def accuracy(month: date) -> float:
        ok = [r for r in story[0] if r.status == "OK" and r.reading_month == month]
        return sum(r.ocr_value == r.accepted_value for r in ok) / len(ok)

    assert accuracy(OCR_DIP_MONTH) < accuracy(date(2026, 5, 1)) - 0.05
    assert accuracy(OCR_DIP_MONTH) < accuracy(date(2026, 10, 1)) - 0.05


def test_cycle_plan_matches_history(world: World) -> None:
    by_route = rows.route_index(world)
    for route in world.routes[:10]:
        plans = rows.cycle_plans(world, route)
        for c in by_route[route.code][:20]:
            for cm in world.history(c):
                plan = plans[cm.index]
                assert plan.scheduled == cm.reading.scheduled
                assert plan.consumption_month == cm.month
                if cm.reading.taken is not None:
                    assert plan.scheduled <= cm.reading.taken < plan.closes_at


def test_not_read_is_recorded_when_the_cycle_closes(world: World, story: Story) -> None:
    closes = {p.cycle_id: p.closes_at for r in world.routes for p in rows.cycle_plans(world, r)}
    nr = [r for r in story[0] if r.status == "NR"]
    assert nr
    for r in nr:
        assert r.taken_at is None
        assert r.recorded_at == closes[r.cycle_id]


def test_cycle_state() -> None:
    day = datetime(2026, 12, 7, 9, 0, tzinfo=IST)
    plan = rows.CyclePlan(
        WorldConfig().uid("trueread-cycle", "test"), "D3S1E1R01", 23,
        date(2026, 12, 1), date(2026, 11, 1),
        datetime(2026, 12, 1, tzinfo=IST), day,
        datetime.combine(date(2026, 12, 10), time(18, 0), IST),
        datetime.combine(date(2026, 12, 15), time(18, 0), IST),
    )  # fmt: skip
    assert rows.cycle_state(plan, None, None, day - timedelta(days=1))[0] == "planned"
    late = rows.cycle_state(plan, None, None, day + timedelta(days=4))
    assert late == ("behind_schedule", None, None, 4)
    started = day + timedelta(hours=1)
    assert rows.cycle_state(plan, started, started, day + timedelta(hours=3))[0] == "in_progress"
    assert rows.cycle_state(plan, started, started, day + timedelta(days=6))[0] == (
        "behind_schedule"
    )
    done = rows.cycle_state(plan, started, plan.closes_at, plan.closes_at)
    assert done == ("completed", started, plan.closes_at, 0)


def test_d3_runs_behind_in_the_latest_cycles(world: World) -> None:
    latest = range(world.config.months - 4, world.config.months)
    d3 = [r for r in world.routes if r.division == "D3"]
    delayed = sum(1 for r in d3 for m in latest if world.route_delay(r.code, m) > 0)
    assert delayed > 0


def test_handhelds_and_readers(world: World) -> None:
    devices, readers = rows.handhelds_and_readers(world, world.now)
    new = [d for d in devices if d.vendor == facts.AWARDED_VENDOR]
    assert len(new) == facts.PO_DELIVERED_BY_NOW
    assert all(facts.PO_DATE < d.delivered_on < world.now.date() for d in new)
    assert {d.po_no for d in new} == {facts.PO_NO}
    serials = {d.serial for d in devices}
    assert len(serials) == len(devices)
    holders = {d.assigned_reader: d.serial for d in devices if d.assigned_reader}
    for r in readers:
        if r.status == "active":
            assert r.handheld_serial is not None
            assert holders[r.employee_code] == r.handheld_serial
    routes_readers = {r.reader for r in world.routes}
    assert routes_readers <= {r.employee_code for r in readers}
    assert {r.role for r in readers} == {"reader", "supervisor"}


def test_meters_lie_near_their_division(world: World) -> None:
    meters = list(rows.meter_rows(world, world.consumers))
    assert len(meters) == len(rows.routed(world))
    assert meters == list(rows.meter_rows(world, world.consumers))
    division = {c.meter_serial: c.division for c in world.consumers}
    reach = rows.SECTION_SPREAD_DEG + rows.METER_SPREAD_DEG
    for m in meters:
        lat, lon = rows.DIVISION_CENTRE[division[m.serial]]
        assert abs(m.latitude - lat) <= reach
        assert abs(m.longitude - lon) <= reach


def test_api_views_mask_consumer_numbers() -> None:
    masked = schema.VIEWS.count("right(r.consumer_number, 4) AS consumer_last4")
    assert masked == 1
    assert schema.VIEWS.count("consumer_number") == masked
    assert "name" not in re.findall(r"\b\w+\b", schema.VIEWS)
    for view in schema.API_VIEWS:
        assert f"CREATE VIEW api.{view} AS" in schema.VIEWS


def test_columns_match_row_types() -> None:
    for table, columns in schema.COLUMNS.items():
        name = table.split(".")[1]
        block = schema.TABLES.split(f"CREATE TABLE {table} (")[1].split(");")[0]
        declared = [line.split()[0] for line in block.strip().splitlines()]
        assert declared == list(columns), name
