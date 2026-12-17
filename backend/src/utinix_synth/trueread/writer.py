"""Write the TrueRead database (``trueread``) on the sources server, and keep it live.

``build`` loads every event before ``until``; ``advance`` adds the events of one window (readings
as they are taken, NR when the cycle closes, reviews when they are done) and moves cycles on.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, LiteralString

import psycopg
from psycopg import errors, sql

from utinix_synth import db
from utinix_synth.trueread import rows, schema
from utinix_synth.trueread.rows import CyclePlan, ReadingRow, ReviewRow
from utinix_synth.world import World, facts
from utinix_synth.world.config import IST
from utinix_synth.world.consumers import Consumer
from utinix_synth.world.history import OCR_DIP_MONTH

DATABASE = "trueread"


def _plans(world: World) -> dict[str, list[CyclePlan]]:
    return {r.code: rows.cycle_plans(world, r) for r in world.routes}


def _cycle_rows(
    conn: psycopg.Connection,
    world: World,
    plans: dict[str, list[CyclePlan]],
    by_route: dict[str, list[Consumer]],
    until: datetime,
) -> list[rows.CycleRow]:
    """Every cycle that exists at ``until``, with its status from the readings loaded so far."""
    seen: dict[Any, tuple[datetime | None, datetime | None]] = {
        cid: (first, last)
        for cid, first, last in conn.execute(
            "SELECT cycle_id, min(taken_at), max(taken_at) FROM reading.readings "
            "WHERE taken_at IS NOT NULL AND recorded_at < %s GROUP BY cycle_id",
            (until,),
        ).fetchall()
    }
    out: list[rows.CycleRow] = []
    for route in world.routes:
        members = by_route.get(route.code, [])
        for plan in plans[route.code]:
            if plan.opens_at >= until:
                continue
            first, last = seen.get(plan.cycle_id, (None, None))
            planned = rows.meters_planned(members, plan.reading_month)
            out.append(rows.cycle_row(plan, first, last, until, planned))
    return out


def _events(
    world: World,
    plans: dict[str, list[CyclePlan]],
    consumers: Iterable[Consumer],
) -> Iterator[tuple[list[ReadingRow], list[ReviewRow]]]:
    """Each route meter's readings and reviews, from one pass over its history."""
    readers = {r.code: r.reader for r in world.routes}
    reviewers = rows.Reviewers(rows.supervisors(world))
    for c in consumers:
        if c.route is None:
            continue
        yield rows.consumer_rows(
            world,
            c,
            world.history(c),
            plans=plans[c.route],
            reader_code=readers[c.route],
            reviewers=reviewers,
        )


def _copy(conn: psycopg.Connection, table: str, data: Iterable[Sequence[object]]) -> int:
    return db.copy_rows(conn, table, schema.COLUMNS[table], data)


def build(world: World, *, until: datetime) -> dict[str, int]:
    """Create and load ``trueread`` with every event before ``until`` (an empty database)."""
    counts: dict[str, int] = {}
    plans = _plans(world)
    by_route = rows.route_index(world)
    consumers = rows.routed(world)
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        conn.execute(schema.TABLES)
        handhelds, readers = rows.handhelds_and_readers(world, until)
        counts["field.readers"] = _copy(conn, "field.readers", readers)
        counts["field.handhelds"] = _copy(conn, "field.handhelds", handhelds)
        counts["field.routes"] = _copy(conn, "field.routes", rows.route_rows(world))
        counts["field.meters"] = _copy(
            conn,
            "field.meters",
            (
                m
                for m in rows.meter_rows(world, consumers)
                if rows.at_midnight(m.installed_on) < until
            ),
        )
        reviews: list[ReviewRow] = []

        def readings() -> Iterator[ReadingRow]:
            for rs, qs in _events(world, plans, consumers):
                yield from (r for r in rs if r.recorded_at < until)
                reviews.extend(rows.review_as_of(q, until) for q in qs if q.queued_at < until)

        counts["reading.readings"] = _copy(conn, "reading.readings", readings())
        counts["qc.reviews"] = _copy(conn, "qc.reviews", reviews)
        counts["reading.cycles"] = _copy(
            conn, "reading.cycles", _cycle_rows(conn, world, plans, by_route, until)
        )
        conn.execute(schema.CONSTRAINTS)
        conn.execute(schema.INDEXES)
        conn.execute(schema.VIEWS)
        conn.execute(db.META_DDL)
        db.set_meta(conn, "loaded_until", until.isoformat())
        db.grant_reader(conn, DATABASE)
    return counts


def _upsert(
    conn: psycopg.Connection,
    table: str,
    data: Iterable[Sequence[object]],
    key: str,
    update: Sequence[str] = (),
) -> int:
    """COPY into a temporary table, then insert (or update ``update`` columns) by ``key``."""
    columns = schema.COLUMNS[table]
    stage = f"stage_{table.replace('.', '_')}"
    conn.execute(
        sql.SQL("CREATE TEMP TABLE {} (LIKE {}) ON COMMIT DROP").format(
            sql.Identifier(stage), sql.Identifier(*table.split("."))
        )
    )
    db.copy_rows(conn, f"pg_temp.{stage}", columns, data)
    action = (
        sql.SQL("DO UPDATE SET {}").format(
            sql.SQL(", ").join(
                sql.SQL("{} = EXCLUDED.{}").format(sql.Identifier(c), sql.Identifier(c))
                for c in update
            )
        )
        if update
        else sql.SQL("DO NOTHING")
    )
    names = sql.SQL(", ").join(sql.Identifier(c) for c in columns)
    cur = conn.execute(
        sql.SQL("INSERT INTO {} ({}) SELECT {} FROM {} ON CONFLICT ({}) {}").format(
            sql.Identifier(*table.split(".")),
            names,
            names,
            sql.Identifier(stage),
            sql.Identifier(key),
            action,
        )
    )
    conn.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(stage)))
    return cur.rowcount


_CYCLE_UPDATE = ("actual_start", "actual_finish", "status", "days_behind", "meters_planned")
_REVIEW_UPDATE = ("status", "reviewer_code", "reviewed_at", "outcome")


def _active(plans: Sequence[CyclePlan], since: datetime, until: datetime) -> bool:
    """Whether any of a route's cycles has events (readings, NR, reviews) in the window."""
    return any(p.scheduled < until and p.closes_at + rows.MAX_REVIEW_LAG >= since for p in plans)


def advance(world: World, *, since: datetime, until: datetime) -> dict[str, int]:
    """Load the events with ``since <= time < until``; idempotent for a repeated window."""
    plans = _plans(world)
    by_route = rows.route_index(world)
    active = [
        c
        for code, members in sorted(by_route.items())
        if _active(plans[code], since, until)
        for c in members
    ]
    counts: dict[str, int] = {}
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        counts["field.meters"] = _upsert(
            conn,
            "field.meters",
            (
                m
                for m in rows.meter_rows(world, rows.routed(world))
                if since <= rows.at_midnight(m.installed_on) < until
            ),
            "serial",
        )
        # Cycles first (readings reference them), then again once the readings are in.
        _upsert(
            conn, "reading.cycles", _cycle_rows(conn, world, plans, by_route, until),
            "cycle_id", _CYCLE_UPDATE,
        )  # fmt: skip
        reviews: list[ReviewRow] = []

        def readings() -> Iterator[ReadingRow]:
            for rs, qs in _events(world, plans, active):
                yield from (r for r in rs if since <= r.recorded_at < until)
                reviews.extend(
                    rows.review_as_of(q, until)
                    for q in qs
                    if q.queued_at < until
                    and (
                        q.queued_at >= since
                        or (q.reviewed_at is not None and since <= q.reviewed_at < until)
                    )
                )

        counts["reading.readings"] = _upsert(conn, "reading.readings", readings(), "reading_id")
        counts["qc.reviews"] = _upsert(conn, "qc.reviews", reviews, "review_id", _REVIEW_UPDATE)
        counts["reading.cycles"] = _upsert(
            conn, "reading.cycles", _cycle_rows(conn, world, plans, by_route, until),
            "cycle_id", _CYCLE_UPDATE,
        )  # fmt: skip
        db.set_meta(conn, "loaded_until", until.isoformat())
    return counts


# ------------------------------------------------------------------ answer keys


def _plain(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.astimezone(IST).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def _records(cur: psycopg.Cursor[Any]) -> list[dict[str, object]]:
    names = [d.name for d in cur.description or ()]
    return [{n: _plain(v) for n, v in zip(names, row, strict=True)} for row in cur.fetchall()]


_ZERO_RUNS = """
WITH r AS (
    SELECT r.meter_serial, rt.division, r.reading_month,
           (r.status = 'OK' AND r.consumption = 0) AS zero,
           row_number() OVER (PARTITION BY r.meter_serial ORDER BY r.reading_month) AS rn
    FROM reading.readings r JOIN field.routes rt ON rt.code = r.route_code
), runs AS (
    SELECT meter_serial, division,
           rn - row_number() OVER (PARTITION BY meter_serial ORDER BY reading_month) AS grp
    FROM r WHERE zero
)
SELECT DISTINCT meter_serial, division FROM runs
GROUP BY meter_serial, division, grp HAVING count(*) >= 3
"""

_LATEST_COMPLETED = """
SELECT max(reading_month) FROM (
    SELECT reading_month FROM reading.cycles GROUP BY reading_month
    HAVING bool_and(status = 'completed')
) m
"""


def answer_keys(world: World) -> dict[str, object]:
    """Expected answers for the TrueRead example cases, computed by SQL on the loaded data."""
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        loaded = db.get_meta(conn, "loaded_until")
        hits = conn.execute(
            f"SELECT division, count(*) AS meters FROM ({_ZERO_RUNS}) h "  # noqa: S608 - constant
            "GROUP BY division ORDER BY division"
        )
        ex15_by_div = {str(d): int(n) for d, n in hits.fetchall()}
        ex15_first = [
            str(s)
            for (s,) in conn.execute(
                f"SELECT meter_serial FROM ({_ZERO_RUNS}) h "  # noqa: S608 - constant
                "ORDER BY meter_serial LIMIT 20"
            ).fetchall()
        ]
        behind = _records(
            conn.execute(
                "SELECT c.route_code, rt.division, c.reading_month, c.scheduled_start, "
                "c.actual_start, c.days_behind FROM reading.cycles c "
                "JOIN field.routes rt ON rt.code = c.route_code "
                "WHERE c.status = 'behind_schedule' "
                "ORDER BY c.days_behind DESC, c.route_code, c.reading_month"
            )
        )
        latest_row = conn.execute(_LATEST_COMPLETED).fetchone()
        latest = latest_row[0] if latest_row else None
        samples = _records(
            conn.execute(
                "SELECT r.meter_serial, r.reading_month, r.photo_key, r.ocr_value, "
                "r.ocr_confidence, r.reader_entry, r.accepted_value, q.outcome "
                "FROM reading.readings r JOIN qc.reviews q ON q.reading_id = r.reading_id "
                "WHERE r.reading_month = %s AND r.ocr_value <> r.accepted_value "
                "AND q.status = 'done' ORDER BY r.meter_serial LIMIT 5",
                (latest,),
            )
        )
        zero = _records(
            conn.execute(
                "SELECT rt.division, count(*) FILTER (WHERE r.consumption = 0) AS zero_meters, "
                "count(*) AS ok_readings FROM reading.readings r "
                "JOIN field.routes rt ON rt.code = r.route_code "
                "WHERE r.reading_month = %s AND r.status = 'OK' "
                "GROUP BY rt.division ORDER BY rt.division",
                (latest,),
            )
        )
        accuracy = _records(
            conn.execute(
                "SELECT * FROM (SELECT reading_month, ok_readings, ocr_matches, accuracy, "
                "ocr_models FROM api.ocr_accuracy_monthly ORDER BY reading_month DESC LIMIT 12) a "
                "ORDER BY reading_month"
            )
        )
    return {
        "EX-15": {
            "question": "Meters with three consecutive OK readings of zero consumption",
            "loaded_until": loaded,
            "count_by_division": ex15_by_div,
            "total": sum(ex15_by_div.values()),
            "first_20_serials": ex15_first,
        },
        "EX-16": {
            "question": "Routes behind schedule",
            "as_of": loaded,
            "routes": behind,
            "count_by_division": _count_by(behind, "division"),
        },
        "EX-22": {
            "question": "Sample readings: photo, OCR value, confidence, accepted value",
            "reading_month": _plain(latest),
            "readings": samples,
        },
        "EX-30": {
            "question": "Zero-consumption meters by division in the latest completed month",
            "reading_month": _plain(latest),
            "by_division": zero,
        },
        "EX-33": {
            "question": "OCR accuracy by month, last 12 months",
            "dip_month": OCR_DIP_MONTH.isoformat(),
            "months": accuracy,
            "world_seed": world.config.seed,
        },
    }


def _count_by(records: Sequence[dict[str, object]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in records:
        k = str(r[key])
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


# ------------------------------------------------------------------ checks

_ORPHANS: dict[str, LiteralString] = {
    "readings without a meter": "SELECT count(*) FROM reading.readings r "
    "WHERE NOT EXISTS (SELECT 1 FROM field.meters m WHERE m.serial = r.meter_serial)",
    "readings without a cycle": "SELECT count(*) FROM reading.readings r "
    "WHERE NOT EXISTS (SELECT 1 FROM reading.cycles c WHERE c.cycle_id = r.cycle_id)",
    "reviews without a reading": "SELECT count(*) FROM qc.reviews q "
    "WHERE NOT EXISTS (SELECT 1 FROM reading.readings r WHERE r.reading_id = q.reading_id)",
    "meters without a route": "SELECT count(*) FROM field.meters m "
    "WHERE NOT EXISTS (SELECT 1 FROM field.routes r WHERE r.code = m.route_code)",
    "duplicate meter-months": "SELECT count(*) FROM (SELECT 1 FROM reading.readings "
    "GROUP BY meter_serial, reading_month HAVING count(*) > 1) d",
    "negative consumption": "SELECT count(*) FROM reading.readings WHERE consumption < 0",
    "consumption not register difference": "SELECT count(*) FROM reading.readings "
    "WHERE status = 'OK' AND consumption IS DISTINCT FROM register_curr - register_prev",
    "doubtful readings without a review": "SELECT count(*) FROM reading.readings r "
    "WHERE r.status = 'OK' AND (r.ocr_confidence < %(threshold)s "
    "OR r.reader_entry IS DISTINCT FROM r.ocr_value) "
    "AND NOT EXISTS (SELECT 1 FROM qc.reviews q WHERE q.reading_id = r.reading_id)",
}


def _full_number_probe(conn: psycopg.Connection) -> list[str]:
    """Text columns of api views that hold a full 12-digit consumer number."""
    columns = conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = 'api' AND data_type IN ('text', 'character varying') "
        "ORDER BY table_name, ordinal_position"
    ).fetchall()
    leaks: list[str] = []
    for view, column in columns:
        found = conn.execute(
            sql.SQL("SELECT EXISTS (SELECT 1 FROM {} WHERE {} ~ {})").format(
                sql.Identifier("api", view), sql.Identifier(column), sql.Literal(r"5\d{11}")
            )
        ).fetchone()
        if found and found[0]:
            leaks.append(f"api.{view}.{column} holds a full consumer number")
    return leaks


def check() -> list[str]:
    """Integrity and masking checks on the loaded database. ``[]`` means clean."""
    problems: list[str] = []
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        valid = {
            str(name): bool(ok)
            for name, ok in conn.execute(
                "SELECT conname, convalidated FROM pg_constraint WHERE contype = 'f'"
            ).fetchall()
        }
        problems += [
            f"foreign key {fk} missing or not validated"
            for fk in schema.FOREIGN_KEYS
            if not valid.get(fk)
        ]
        for label, query in _ORPHANS.items():
            row = conn.execute(query, {"threshold": facts.OCR_REVIEW_BELOW_CONFIDENCE}).fetchone()
            if row and row[0]:
                problems.append(f"{label}: {row[0]}")
        problems += _full_number_probe(conn)
        missing = conn.execute(
            "SELECT count(*) FROM synth.meta WHERE key = 'loaded_until'"
        ).fetchone()
        if not missing or not missing[0]:
            problems.append("synth.meta has no loaded_until")
    problems += _reader_probe()
    return problems


def _reader_probe() -> list[str]:
    """The reader login may select from ``api`` and nothing else."""
    problems: list[str] = []
    with psycopg.connect(db.sources_reader_dsn(DATABASE), autocommit=True) as conn:
        for table in (*schema.RAW_TABLES, "synth.meta"):
            try:
                conn.execute(
                    sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(*table.split(".")))
                )
            except errors.InsufficientPrivilege:
                continue
            problems.append(f"reader can read {table}")
        for view in schema.API_VIEWS:
            try:
                conn.execute(
                    sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier("api", view))
                )
            except errors.InsufficientPrivilege:
                problems.append(f"reader cannot read api.{view}")
    return problems
