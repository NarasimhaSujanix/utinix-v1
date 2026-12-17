"""Write the billing replica: build once, then advance with the live feed.

``build`` walks the world's histories exactly once, streaming bills and payments into COPY on
two extra connections while it collects everything else; keys, foreign keys and indexes come
after the load. ``advance`` inserts the events of a window and rewrites rows whose state
changed in it; it is idempotent for a repeated window.
"""

from __future__ import annotations

import json
import queue
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal

import psycopg
from psycopg import errors, sql

from utinix_synth import db
from utinix_synth.billing import rows, rules, schema, views
from utinix_synth.billing.entities import Lifecycle, Row, changed_in
from utinix_synth.world import World, WorldConfig, build_world, facts
from utinix_synth.world.geography import HIGH_LOSS_FEEDER

DATABASE = "billing"
_CHUNK = 5_000
_END = None  # queue sentinel: the producer finished
_ABORT: list[Row] = []  # queue sentinel: the producer failed


class _Stream:
    """Feeds one COPY on its own connection from the main thread's scan, in chunks."""

    def __init__(self) -> None:
        self.q: queue.Queue[list[Row] | None] = queue.Queue(maxsize=64)
        self.buf: list[Row] = []

    def add(self, row: Row) -> None:
        self.buf.append(row)
        if len(self.buf) >= _CHUNK:
            self.q.put(self.buf)
            self.buf = []

    def close(self, *, failed: bool) -> None:
        if failed:
            self.q.put(_ABORT)
            return
        if self.buf:
            self.q.put(self.buf)
        self.q.put(_END)

    def rows(self) -> Iterator[Row]:
        while True:
            chunk = self.q.get()
            if chunk is None:
                return
            if chunk is _ABORT:
                raise RuntimeError("billing scan failed; aborting the COPY")
            yield from chunk


def _copy_stream(table: schema.Table, stream: _Stream) -> int:
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        n = db.copy_rows(conn, table.name, table.columns, stream.rows())
        conn.commit()
    return n


def _world_rows(world: World, until: datetime) -> dict[str, list[Row]]:
    """Every table except bills and payments, as of ``until`` (world-only data)."""
    out: dict[str, list[Row]] = {}
    out.update(rows.network_rows(world))
    out.update(rows.tariff_rows())
    out.update(rows.procurement_rows())
    for t, table, row in rows.consumer_events(world):
        if t < until:
            out.setdefault(table, []).append(row)
    out[schema.APPLICATIONS.name] = _states(rows.applications(world), until)
    out[schema.COMPLAINTS.name] = _states(rows.complaints(world), until)
    incidents = rows.incidents(world)
    out[schema.INCIDENTS.name] = _states(incidents, until)
    out[schema.WORK_NOTES.name] = [r for i in incidents for t, r in i.note_rows() if t < until]
    out[schema.PO_DELIVERIES.name] = _before(rows.delivery_rows(world), until)
    out[schema.SLA_PERFORMANCE.name] = _before(rows.sla_rows(world), until)
    return out


def _states(entities: Iterable[Lifecycle], until: datetime) -> list[Row]:
    return [e.row(until) for e in entities if e.created < until]


def _before(timed: Iterable[tuple[datetime, Row]], until: datetime) -> list[Row]:
    return [r for t, r in timed if t < until]


def _window(timed: Iterable[tuple[datetime, Row]], since: datetime, until: datetime) -> list[Row]:
    return [r for t, r in timed if since <= t < until]


_SCANS: dict[WorldConfig, rows.Scan] = {}  # per process: later events from the last scan


def _config_meta(config: WorldConfig) -> str:
    raw = asdict(config)
    raw["now"] = config.now.isoformat()
    return json.dumps(raw, sort_keys=True)


def _config_from_meta(text: str) -> WorldConfig:
    raw = json.loads(text)
    return WorldConfig(
        seed=int(raw["seed"]), consumers=int(raw["consumers"]), staff=int(raw["staff"]),
        first_month=(int(raw["first_month"][0]), int(raw["first_month"][1])),
        months=int(raw["months"]), now=datetime.fromisoformat(str(raw["now"])),
    )  # fmt: skip


def build(world: World, *, until: datetime) -> dict[str, int]:
    """Create and load the whole replica with every event before ``until``."""
    counts: dict[str, int] = {}
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        for name in schema.SCHEMAS:
            conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(name)))
        for table in schema.TABLES:
            conn.execute(table.create())
        conn.execute(db.META_DDL)
        conn.commit()

        bills, payments = _Stream(), _Stream()
        with ThreadPoolExecutor(max_workers=2) as pool:
            fb = pool.submit(_copy_stream, schema.BILLS, bills)
            fp = pool.submit(_copy_stream, schema.PAYMENTS, payments)
            failed = True
            try:
                scan = rows.scan(world, until, bills.add, payments.add)
                failed = False
            finally:
                bills.close(failed=failed)
                payments.close(failed=failed)
            counts[schema.BILLS.name] = fb.result()
            counts[schema.PAYMENTS.name] = fp.result()
        _SCANS[world.config] = scan

        loaded = _world_rows(world, until)
        loaded[schema.FEEDER_ENERGY.name] = _before(scan.feeder_rows(world), until)
        loaded[schema.NOTICES.name] = _states(scan.notices, until)
        loaded[schema.VIGILANCE.name] = _states(scan.cases, until)
        for table in schema.TABLES:
            if table.name in counts:
                continue
            counts[table.name] = db.copy_rows(
                conn, table.name, table.columns, loaded.get(table.name, [])
            )
        for table in schema.TABLES:
            conn.execute(table.add_key())
        for fk in schema.FOREIGN_KEYS:
            conn.execute(fk.add())
        for statement in schema.INDEXES:
            conn.execute(statement)
        for view in views.VIEWS:
            conn.execute(view)
        conn.execute(views.complaints_view())
        db.set_meta(conn, "loaded_until", until.isoformat())
        db.set_meta(conn, "world_config", _config_meta(world.config))
        conn.execute(
            sql.SQL("ALTER DATABASE {} SET timezone TO 'Asia/Kolkata'").format(
                sql.Identifier(DATABASE)
            )
        )
        db.grant_reader(conn, DATABASE)
        conn.commit()
        conn.execute("ANALYZE")
        conn.commit()
    return counts


def _scan_for(world: World, since: datetime) -> rows.Scan:
    cached = _SCANS.get(world.config)
    if cached is None or cached.cutoff > since:
        cached = rows.scan(world, since, None, None)
        _SCANS[world.config] = cached
    return cached


def _upsert(conn: psycopg.Connection, table: schema.Table, data: Sequence[Row]) -> int:
    """Insert rows; on a key clash, rewrite mutable rows and leave immutable ones alone."""
    if not data:
        return 0
    stage = sql.Identifier(f"stage_{table.name.replace('.', '_')}")
    conn.execute(
        sql.SQL("CREATE TEMP TABLE {} (LIKE {}) ON COMMIT DROP").format(stage, table.ident)
    )
    with conn.cursor() as cur:
        statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
            stage, sql.SQL(", ").join(sql.Identifier(c) for c in table.columns)
        )
        with cur.copy(statement) as copy:
            for row in data:
                copy.write_row(row)
    cols = sql.SQL(", ").join(sql.Identifier(c) for c in table.columns)
    keys = sql.SQL(", ").join(sql.Identifier(k) for k in table.key)
    if table.mutable:
        updates = sql.SQL(", ").join(
            sql.SQL("{} = EXCLUDED.{}").format(sql.Identifier(c), sql.Identifier(c))
            for c in table.columns
            if c not in table.key
        )
        action = sql.SQL("DO UPDATE SET {} WHERE (t.*) IS DISTINCT FROM (EXCLUDED.*)").format(
            updates
        )
    else:
        action = sql.SQL("DO NOTHING")
    cur = conn.execute(
        sql.SQL("INSERT INTO {} AS t ({}) SELECT {} FROM {} ON CONFLICT ({}) {}").format(
            table.ident, cols, cols, stage, keys, action
        )
    )
    conn.execute(sql.SQL("DROP TABLE {}").format(stage))
    return max(cur.rowcount, 0)


def _changed(entities: Iterable[Lifecycle], since: datetime, until: datetime) -> list[Row]:
    return [e.row(until) for e in entities if changed_in(e, since, until)]


def advance(world: World, *, since: datetime, until: datetime) -> dict[str, int]:
    """Live feed: write events in [since, until) and state changes in that window."""
    scan = _scan_for(world, since)
    incidents = rows.incidents(world)
    people = rows.consumer_events(world)

    def people_rows(table: str) -> list[Row]:
        return [r for t, name, r in people if name == table and since <= t < until]

    batches: list[tuple[schema.Table, list[Row]]] = [
        (schema.CONSUMERS, people_rows(schema.CONSUMERS.name)),
        (schema.METERS, people_rows(schema.METERS.name)),
        (schema.SECURITY_DEPOSITS, people_rows(schema.SECURITY_DEPOSITS.name)),
        (schema.APPLICATIONS, _changed(rows.applications(world), since, until)),
        (schema.BILLS, _window(scan.later_bills, since, until)),
        (schema.PAYMENTS, _window(scan.later_payments, since, until)),
        (schema.NOTICES, _changed(scan.notices, since, until)),
        (schema.VIGILANCE, _changed(scan.cases, since, until)),
        (schema.FEEDER_ENERGY, _window(scan.feeder_rows(world), since, until)),
        (schema.COMPLAINTS, _changed(rows.complaints(world), since, until)),
        (schema.INCIDENTS, _changed(incidents, since, until)),
        (schema.WORK_NOTES, _window((n for i in incidents for n in i.note_rows()), since, until)),
        (schema.PO_DELIVERIES, _window(rows.delivery_rows(world), since, until)),
        (schema.SLA_PERFORMANCE, _window(rows.sla_rows(world), since, until)),
    ]
    counts: dict[str, int] = {}
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        for table, data in batches:
            counts[table.name] = _upsert(conn, table, data)
        db.set_meta(conn, "loaded_until", until.isoformat())
        conn.commit()
    return counts


# ---------------------------------------------------------------- answer keys


def _rupees(paise: object) -> float:
    return round(int(str(paise)) / 100, 2)


def _num(value: object) -> float:
    return float(value) if isinstance(value, Decimal | int | float) else float(str(value))


def answer_keys(world: World) -> dict[str, object]:
    """Expected answers for the example cases, computed by SQL on the loaded replica."""
    keys: dict[str, object] = {}
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        asof = conn.execute("SELECT value FROM synth.meta WHERE key = 'loaded_until'").fetchone()
        keys["as_of"] = None if asof is None else str(asof[0])
        keys["EX-05"] = _ex05(conn)
        keys["EX-06"] = _ex06(conn)
        keys["EX-08"] = _ex08(conn)
        keys["EX-09"] = _ex09(conn)
        keys["EX-12"] = _ticket(conn, facts.TICKET_EX12)
        keys["EX-14"] = _ex14(conn)
        keys["EX-17"] = _ex17(conn)
        keys["EX-18"] = _ex18(conn, world)
        keys["EX-20"] = _ex20(conn)
        keys["EX-27"] = _ex27(conn)
        keys["EX-30"] = _ex30(conn)
        keys["EX-31"] = _ex31(conn)
        keys["EX-34"] = _ex34(conn)
        keys["EX-38"] = _ticket(conn, facts.TICKET_EX38)
    return keys


def _ex05(conn: psycopg.Connection) -> dict[str, object]:
    row = conn.execute(
        """SELECT o.code, r.fixed_paise_per_kw, r.fixed_paise_per_kw * 6
        FROM billing.tariff_orders o
        JOIN billing.tariff_rates r ON r.order_code = o.code AND r.category_code = 'DOM'
        WHERE o.effective_from <= (SELECT (value::timestamptz AT TIME ZONE 'Asia/Kolkata')::date
                                   FROM synth.meta WHERE key = 'loaded_until')
        ORDER BY o.effective_from DESC LIMIT 1"""
    ).fetchone()
    if row is None:
        return {}
    return {
        "order": row[0], "category": "DOM", "load_kw": 6, "paise_per_kw": row[1],
        "fixed_charge_paise_per_month": row[2], "fixed_charge_rupees_per_month": _rupees(row[2]),
    }  # fmt: skip


def _ex06(conn: psycopg.Connection) -> list[dict[str, object]]:
    changes: list[dict[str, object]] = []
    for cat, field, old, new in conn.execute(
        """SELECT a.category_code, f.field, f.old, f.new
        FROM billing.tariff_rates a
        JOIN billing.tariff_rates b ON b.category_code = a.category_code
        CROSS JOIN LATERAL (VALUES
            ('fixed_paise_per_kw', a.fixed_paise_per_kw, b.fixed_paise_per_kw),
            ('duty_pct', a.duty_pct, b.duty_pct),
            ('kj_monthly_paise', a.kj_monthly_paise, b.kj_monthly_paise)) f(field, old, new)
        WHERE a.order_code = 'TO-2025' AND b.order_code = 'TO-2026' AND f.old <> f.new
        UNION ALL
        SELECT a.category_code, 'slab ' || a.slab_no || ' paise_per_kwh', a.paise_per_kwh,
               b.paise_per_kwh
        FROM billing.tariff_slabs a
        JOIN billing.tariff_slabs b ON b.category_code = a.category_code
             AND b.slab_no = a.slab_no
        WHERE a.order_code = 'TO-2025' AND b.order_code = 'TO-2026'
          AND a.paise_per_kwh <> b.paise_per_kwh
        ORDER BY 1, 2"""
    ).fetchall():
        changes.append({"category": cat, "field": field, "TO-2025": old, "TO-2026": new})
    return changes


def _ex08(conn: psycopg.Connection) -> dict[str, object]:
    """A DOM consumer whose October 2026 bill (bill date) is high: an adjustment after
    average bills, catching up the units the averages missed."""
    row = conn.execute(
        """WITH oct AS (
            SELECT b.*, c.name, c.category_code
            FROM billing.bills b JOIN billing.consumers c USING (consumer_number)
            WHERE b.basis = 'adjustment' AND c.category_code = 'DOM'
              AND date_trunc('month', b.bill_date AT TIME ZONE 'Asia/Kolkata') = '2026-10-01'),
        prev AS (
            SELECT o.consumer_number, o.consumption_month,
                   (SELECT array_agg(p.basis ORDER BY p.consumption_month DESC)
                    FROM (SELECT basis, consumption_month FROM billing.bills p
                          WHERE p.consumer_number = o.consumer_number
                            AND p.consumption_month < o.consumption_month
                          ORDER BY consumption_month DESC LIMIT 4) p) AS bases,
                   (SELECT avg(p.billed_kwh) FROM billing.bills p
                    WHERE p.consumer_number = o.consumer_number AND p.basis = 'actual'
                      AND p.consumption_month < o.consumption_month
                      AND p.consumption_month >= o.consumption_month - interval '12 months')
                       AS usual_kwh
            FROM oct o)
        SELECT o.consumer_number, o.name, o.consumption_month, o.bill_number, o.bill_date,
               o.billed_kwh, o.energy_paise, o.fixed_paise, o.duty_paise, o.meter_rent_paise,
               o.arrears_paise, o.dps_paise, o.rebate_paise, o.payable_paise, p.bases,
               round(p.usual_kwh)
        FROM oct o JOIN prev p USING (consumer_number, consumption_month)
        WHERE p.bases[1] = 'average' AND cardinality(p.bases) = 4 AND p.usual_kwh > 0
          AND o.billed_kwh >= 2 * p.usual_kwh AND o.arrears_paise = 0
        ORDER BY o.billed_kwh / p.usual_kwh DESC, o.consumer_number LIMIT 1"""
    ).fetchone()
    if row is None:
        return {}
    current = int(row[6]) + int(row[7]) + int(row[8]) + int(row[9])
    return {
        "consumer_number": row[0], "name": row[1], "consumption_month": str(row[2]),
        "bill_number": row[3], "bill_date": row[4].isoformat(), "basis": "adjustment",
        "billed_kwh": row[5], "usual_kwh": int(row[15]),
        "previous_bases_newest_first": list(row[14]),
        "energy_paise": row[6], "fixed_paise": row[7], "duty_paise": row[8],
        "meter_rent_paise": row[9], "current_paise": current, "arrears_paise": row[10],
        "dps_paise": row[11], "rebate_paise": row[12], "payable_paise": row[13],
        "payable_rupees": _rupees(row[13]),
    }  # fmt: skip


def _ex09(conn: psycopg.Connection) -> dict[str, object]:
    po = conn.execute(
        """SELECT po_number, vendor_code, quantity, unit_price_paise, delivery_due,
                  delivered_qty, on_time_qty, pending_qty, weeks_late_as_of, ld_delivered_paise,
                  ld_pending_paise, as_of
        FROM api.purchase_orders WHERE po_number = %s""",
        (facts.PO_NO,),
    ).fetchone()
    if po is None:
        return {}
    batches = conn.execute(
        """SELECT batch_no, delivered_on, quantity, weeks_late, ld_pct, ld_paise
        FROM api.po_deliveries WHERE po_number = %s ORDER BY batch_no""",
        (facts.PO_NO,),
    ).fetchall()
    total = int(po[9]) + int(po[10])
    return {
        "po_number": po[0], "vendor": facts.AWARDED_VENDOR, "quantity": po[2],
        "unit_price_rupees": _rupees(po[3]), "delivery_due": str(po[4]), "delivered": po[5],
        "delivered_on_time": po[6], "pending": po[7], "weeks_late_as_of": po[8],
        "batches": [
            {"batch": b[0], "delivered_on": str(b[1]), "quantity": b[2], "weeks_late": b[3],
             "ld_pct": _num(b[4]), "ld_rupees": _rupees(b[5])}
            for b in batches
        ],
        "ld_on_late_batches_rupees": _rupees(po[9]),
        "ld_on_pending_rupees": _rupees(po[10]),
        "ld_total_rupees": _rupees(total),
        "as_of": po[11].isoformat(),
    }  # fmt: skip


def _ex14(conn: psycopg.Connection) -> dict[str, object]:
    bids = conn.execute(
        """SELECT vendor_name, price_per_unit_rupees, total_paise, warranty_months,
                  delivery_weeks, ocr_accuracy_claim_pct, technical_score, price_rank, awarded
        FROM api.bids WHERE tender_number = %s ORDER BY price_rank""",
        (facts.TENDER_NO,),
    ).fetchall()
    listed: list[dict[str, object]] = [
        {"vendor": b[0], "price_per_unit_rupees": _num(b[1]), "total_rupees": _rupees(b[2]),
         "warranty_months": b[3], "delivery_weeks": b[4], "ocr_accuracy_claim_pct": _num(b[5]),
         "technical_score": b[6], "price_rank": b[7], "awarded": b[8]}
        for b in bids
    ]  # fmt: skip
    best_tech = max(bids, key=lambda b: int(b[6]))[0] if bids else None
    fastest = min(bids, key=lambda b: int(b[4]))[0] if bids else None
    return {
        "tender": facts.TENDER_NO, "bids": listed, "lowest_price": bids[0][0] if bids else None,
        "highest_technical_score": best_tech, "fastest_delivery": fastest,
        "awarded": facts.AWARDED_VENDOR,
    }  # fmt: skip


def _ex17(conn: psycopg.Connection) -> dict[str, object]:
    out: dict[str, object] = {}
    for division, billed, collected in conn.execute(
        """SELECT division_code, sum(billed_paise), sum(collected_paise)
        FROM api.collections_by_division_month
        WHERE month >= '2025-04-01' AND month < '2026-04-01'
        GROUP BY division_code ORDER BY division_code"""
    ).fetchall():
        out[str(division)] = {
            "billed_rupees": _rupees(billed), "collected_rupees": _rupees(collected),
            "collection_efficiency": round(int(collected) / int(billed), 4),
        }  # fmt: skip
    return {"period": "FY 2025-26 (bill and payment dates Apr 2025 - Mar 2026)", **out}


def _ex18(conn: psycopg.Connection, world: World) -> dict[str, object]:
    month_row = conn.execute("SELECT max(month) FROM network.feeder_energy").fetchone()
    if month_row is None or month_row[0] is None:
        return {}
    month: date = month_row[0]
    divisions = {
        str(d): {"atc_loss": _num(a), "billing_efficiency": _num(b),
                 "collection_efficiency": _num(c)}
        for d, a, b, c in conn.execute(
            """SELECT division_code, atc_loss, billing_efficiency, collection_efficiency
            FROM api.atc_loss_by_division_month WHERE month = %s ORDER BY division_code""",
            (month,),
        ).fetchall()
    }  # fmt: skip
    worst = conn.execute(
        """SELECT feeder_code, feeder_name, division_code, atc_loss, billing_efficiency
        FROM api.atc_loss_by_feeder_month WHERE month = %s ORDER BY atc_loss DESC LIMIT 2""",
        (month,),
    ).fetchall()
    return {
        "month": str(month), "divisions": divisions,
        "worst_feeder": {"code": worst[0][0], "name": worst[0][1], "division": worst[0][2],
                         "atc_loss": _num(worst[0][3]),
                         "billing_efficiency": _num(worst[0][4])},
        "runner_up_atc_loss": _num(worst[1][3]) if len(worst) > 1 else None,
        "planted_feeder": HIGH_LOSS_FEEDER,
        "worst_is_planted": worst[0][0] == HIGH_LOSS_FEEDER,
        "consumers_in_world": len(world.consumers),
    }  # fmt: skip


def _ex20(conn: psycopg.Connection) -> dict[str, object]:
    sample = conn.execute(
        """SELECT c.consumer_number, c.name FROM billing.consumers c
        WHERE c.division_code = 'D1' AND c.category_code = 'DOM'
          AND (SELECT count(*) FROM billing.payments p
               WHERE p.consumer_number = c.consumer_number) >= 20
        ORDER BY c.consumer_number LIMIT 1"""
    ).fetchone()
    if sample is None:
        return {}
    payments = conn.execute(
        """SELECT receipt_number, paid_at, amount_paise, mode FROM billing.payments
        WHERE consumer_number = %s ORDER BY paid_at DESC LIMIT 6""",
        (sample[0],),
    ).fetchall()
    return {
        "consumer_number": sample[0], "name": sample[1],
        "payments_newest_first": [
            {"receipt": p[0], "paid_at": p[1].isoformat(), "amount_rupees": _rupees(p[2]),
             "mode": p[3]}
            for p in payments
        ],
    }  # fmt: skip


def _ex27(conn: psycopg.Connection) -> dict[str, object]:
    rows_ = conn.execute(
        """WITH m AS (
            SELECT date_trunc('month', (SELECT value::timestamptz FROM synth.meta
                                        WHERE key = 'loaded_until') AT TIME ZONE 'Asia/Kolkata')
                   - interval '1 month' AS start)
        SELECT complaint_type, count(*) FROM crm.complaints, m
        WHERE registered_at AT TIME ZONE 'Asia/Kolkata' >= m.start
          AND registered_at AT TIME ZONE 'Asia/Kolkata' < m.start + interval '1 month'
        GROUP BY complaint_type ORDER BY count(*) DESC, complaint_type"""
    ).fetchall()
    month = conn.execute(
        """SELECT (date_trunc('month', value::timestamptz AT TIME ZONE 'Asia/Kolkata')
                   - interval '1 month')::date FROM synth.meta WHERE key = 'loaded_until'"""
    ).fetchone()
    return {
        "month": str(month[0]) if month else None,
        "total": sum(int(r[1]) for r in rows_),
        "by_type": [{"type": r[0], "count": r[1]} for r in rows_],
    }


def _ex30(conn: psycopg.Connection) -> dict[str, object]:
    by_div = conn.execute(
        """SELECT division_code, count(*) FROM api.zero_consumption_accounts
        WHERE zero_months >= 3 GROUP BY division_code ORDER BY division_code"""
    ).fetchall()
    return {
        "rule": "latest 3 or more consecutive bills with 0 kWh",
        "by_division": {str(d): int(n) for d, n in by_div},
        "total": sum(int(n) for _, n in by_div),
    }


def _ex31(conn: psycopg.Connection) -> dict[str, object]:
    row = conn.execute(
        """SELECT count(*), sum(outstanding_paise), sum(days_0_30_paise), sum(days_31_60_paise),
                  sum(days_61_90_paise), sum(days_90_plus_paise), max(as_of)
        FROM api.arrears_ageing"""
    ).fetchone()
    if row is None:
        return {}
    return {
        "accounts_with_dues": row[0], "outstanding_rupees": _rupees(row[1]),
        "days_0_30_rupees": _rupees(row[2]), "days_31_60_rupees": _rupees(row[3]),
        "days_61_90_rupees": _rupees(row[4]), "days_90_plus_rupees": _rupees(row[5]),
        "as_of": row[6].isoformat() if row[6] else None,
    }  # fmt: skip


def _ex34(conn: psycopg.Connection) -> dict[str, object]:
    quarters = conn.execute(
        """SELECT quarter_start, months_reported, hours_beyond, breaches, penalty_pct_uncapped,
                  penalty_pct, penalty_paise
        FROM api.sla_penalty_by_quarter WHERE contract_number = %s ORDER BY quarter_start""",
        (facts.SLA_CONTRACT_NO,),
    ).fetchall()
    worst = conn.execute(
        """SELECT month, uptime_pct, avg_response_hours_rural, breaches_rural, hours_beyond,
                  penalty_paise
        FROM api.sla_performance WHERE contract_number = %s
        ORDER BY hours_beyond DESC LIMIT 1""",
        (facts.SLA_CONTRACT_NO,),
    ).fetchone()
    return {
        "contract": facts.SLA_CONTRACT_NO, "vendor": facts.SLA_VENDOR,
        "quarters": [
            {"quarter_start": str(q[0]), "months_reported": q[1], "hours_beyond": _num(q[2]),
             "breaches": q[3], "penalty_pct_uncapped": _num(q[4]), "penalty_pct": _num(q[5]),
             "penalty_rupees": _rupees(q[6])}
            for q in quarters
        ],
        "worst_month": None if worst is None else {
            "month": str(worst[0]), "uptime_pct": _num(worst[1]),
            "avg_response_hours_rural": _num(worst[2]), "breaches_rural": worst[3],
            "hours_beyond": _num(worst[4]), "penalty_rupees_uncapped": _rupees(worst[5]),
        },
    }  # fmt: skip


def _ticket(conn: psycopg.Connection, number: str) -> dict[str, object]:
    row = conn.execute(
        """SELECT ticket_number, title, category, priority, status, raised_by,
                  raised_from_office, assignee, approval_requested_from, created_at
        FROM itsm.incidents WHERE ticket_number = %s""",
        (number,),
    ).fetchone()
    if row is None:
        return {}
    notes = conn.execute(
        "SELECT noted_at, note FROM itsm.work_notes WHERE ticket_number = %s ORDER BY note_seq",
        (number,),
    ).fetchall()
    return {
        "ticket": row[0], "title": row[1], "category": row[2], "priority": row[3],
        "status": row[4], "raised_by": row[5], "raised_from_office": row[6],
        "assignee": row[7], "approval_requested_from": row[8], "created_at": row[9].isoformat(),
        "work_notes": [{"at": n[0].isoformat(), "note": n[1]} for n in notes],
    }  # fmt: skip


# ---------------------------------------------------------------- check


def check() -> list[str]:
    """Problems found by SQL on the loaded replica; [] means clean."""
    problems: list[str] = []
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        for fk in schema.FOREIGN_KEYS:
            row = conn.execute(fk.orphans()).fetchone()
            if row and int(row[0]):
                problems.append(f"{row[0]} orphan rows in {fk.label}")
        bad = conn.execute(
            """SELECT count(*) FROM billing.bills
            WHERE payable_paise <> arrears_paise + energy_paise + fixed_paise + duty_paise
                                   + meter_rent_paise + dps_paise - rebate_paise"""
        ).fetchone()
        if bad and int(bad[0]):
            problems.append(f"{bad[0]} bills where payable != arrears + current + dps - rebate")
        meta = conn.execute(
            "SELECT key, value FROM synth.meta WHERE key IN ('loaded_until', 'world_config')"
        ).fetchall()
        settings = {str(k): str(v) for k, v in meta}
        if "loaded_until" not in settings or "world_config" not in settings:
            return [*problems, "synth.meta lacks loaded_until or world_config"]
        until = datetime.fromisoformat(settings["loaded_until"])
        problems += _totals(conn, _config_from_meta(settings["world_config"]), until)
        problems += _api_leaks(conn)
    problems += _reader_walls()
    return problems


def _totals(conn: psycopg.Connection, config: WorldConfig, until: datetime) -> list[str]:
    world = build_world(config)
    bills = bill_sum = pays = pay_sum = 0
    for _, months in world.histories():
        for cm in months:
            if cm.bill.bill_date < until:
                bills += 1
                bill_sum += cm.bill.payable
            for p in cm.payments:
                if p.paid_at < until:
                    pays += 1
                    pay_sum += p.amount
    row = conn.execute(
        """SELECT (SELECT count(*) FROM billing.bills),
                  (SELECT coalesce(sum(payable_paise), 0) FROM billing.bills),
                  (SELECT count(*) FROM billing.payments),
                  (SELECT coalesce(sum(amount_paise), 0) FROM billing.payments)"""
    ).fetchone()
    loaded = tuple(int(v) for v in row) if row else (0, 0, 0, 0)
    if loaded != (bills, bill_sum, pays, pay_sum):
        return [
            f"bills/payments (count, paise) {loaded} != world {(bills, bill_sum, pays, pay_sum)}"
        ]
    return []


def _api_leaks(conn: psycopg.Connection) -> list[str]:
    problems: list[str] = []
    columns = conn.execute(
        """SELECT table_name, array_agg(column_name::text ORDER BY ordinal_position)
        FROM information_schema.columns
        WHERE table_schema = 'api' AND data_type IN ('text', 'character varying')
        GROUP BY table_name ORDER BY table_name"""
    ).fetchall()
    for view, cols in columns:
        joined = sql.SQL(" || ' ' || ").join(
            sql.SQL("coalesce({}, '')").format(sql.Identifier(c)) for c in cols
        )
        row = conn.execute(
            sql.SQL("SELECT count(*) FROM {} WHERE {} ~ %s OR {} ~ %s").format(
                sql.Identifier("api", str(view)), joined, joined
            ),
            (rules.LEAK_AADHAAR, rules.LEAK_PHONE),
        ).fetchone()
        if row and int(row[0]):
            problems.append(f"api.{view}: {row[0]} rows show an unmasked Aadhaar or phone")
    planted = conn.execute(
        "SELECT count(*) FROM crm.complaints WHERE description ~ %s",
        (rules.LEAK_AADHAAR,),
    ).fetchone()
    if not planted or not int(planted[0]):
        problems.append("EX-19: no complaint text carries a synthetic Aadhaar")
    return problems


def _can_read(conn: psycopg.Connection, query: sql.Composed | sql.SQL) -> bool:
    try:
        conn.execute(query)
    except errors.InsufficientPrivilege:
        return False
    return True


def _reader_walls() -> list[str]:
    problems: list[str] = []
    with psycopg.connect(db.sources_reader_dsn(DATABASE), autocommit=True) as conn:
        for name in schema.SCHEMAS:
            query = sql.SQL("SELECT 1 FROM {} LIMIT 1").format(_first_table(name))
            if name != "api" and _can_read(conn, query):
                problems.append(f"the reader can read schema {name}")
        if _can_read(conn, sql.SQL("SELECT 1 FROM synth.meta LIMIT 1")):
            problems.append("the reader can read synth.meta")
        if not _can_read(conn, sql.SQL("SELECT count(*) FROM api.consumers")):
            problems.append("the reader cannot read api.consumers")
    return problems


def _first_table(schema_name: str) -> sql.Identifier:
    if schema_name == "api":
        return sql.Identifier("api", "consumers")
    table = next(t for t in schema.TABLES if t.name.startswith(schema_name + "."))
    return table.ident
