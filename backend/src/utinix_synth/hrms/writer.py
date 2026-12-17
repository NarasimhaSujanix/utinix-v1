"""The ``hrms`` source database: a SuccessFactors-like HRMS, with masked ``api`` views.

Schemas: ``org`` (departments, offices, designations, grades), ``employee`` (people with their
personal data, job history), ``leave`` (types, eligibility rules, credits, balances,
applications) and ``api`` (what a Utinix connector may read: no Aadhaar, birth date, personal
mobile, home address, gender or free-text reason). No salary or payroll data exists here.

The orchestrator calls ``build`` once, ``advance`` for the live feed, then ``answer_keys`` and
``check``. Everything is computed from the world by ``model``; nothing here invents a value.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Iterator, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, LiteralString, cast

import psycopg
from psycopg import errors, sql

from utinix_synth import db
from utinix_synth.hrms import model
from utinix_synth.world import World

DATABASE = "hrms"
RAW_SCHEMAS = ("org", "employee", "leave", "synth")

DDL = """
CREATE SCHEMA org;
CREATE SCHEMA employee;
CREATE SCHEMA leave;
CREATE SCHEMA api;

CREATE TABLE org.grade (
    code text PRIMARY KEY CHECK (code ~ '^N?E[0-9]$'),
    rank smallint NOT NULL UNIQUE,
    cadre text NOT NULL CHECK (cadre IN ('executive', 'non-executive'))
);
CREATE TABLE org.department (
    code text PRIMARY KEY,
    name text NOT NULL UNIQUE,
    head_code text NOT NULL
);
CREATE TABLE org.office (
    code text PRIMARY KEY,
    name text NOT NULL,
    level text NOT NULL CHECK (level IN ('hq', 'division', 'subdivision', 'section')),
    parent_code text REFERENCES org.office (code),
    division_code text REFERENCES org.office (code),
    town text NOT NULL,
    pin integer NOT NULL CHECK (pin BETWEEN 100000 AND 999999),
    CHECK ((level = 'hq') = (parent_code IS NULL))
);
CREATE TABLE org.designation (
    code text PRIMARY KEY,
    title text NOT NULL UNIQUE,
    department_code text NOT NULL REFERENCES org.department (code),
    grade_code text NOT NULL REFERENCES org.grade (code),
    office_level text NOT NULL CHECK (office_level IN ('hq', 'division', 'subdivision', 'section')),
    employment_type text NOT NULL CHECK (employment_type IN ('regular', 'contract'))
);

CREATE TABLE employee.employee (
    code text PRIMARY KEY CHECK (code ~ '^KP[0-9]{5}$'),
    id uuid NOT NULL UNIQUE,
    given_name text NOT NULL,
    surname text NOT NULL,
    gender text NOT NULL CHECK (gender IN ('M', 'F')),
    birth_date date NOT NULL,
    aadhaar text NOT NULL UNIQUE CHECK (aadhaar ~ '^[0-9]{12}$'),
    personal_mobile text NOT NULL CHECK (personal_mobile ~ '^[0-9]{10}$'),
    home_address text NOT NULL,
    official_email text NOT NULL UNIQUE CHECK (official_email ~ '^[^@\\s]+@[^@\\s]+$'),
    languages text[] NOT NULL,
    department_code text NOT NULL REFERENCES org.department (code),
    designation_code text NOT NULL REFERENCES org.designation (code),
    grade_code text NOT NULL REFERENCES org.grade (code),
    office_code text NOT NULL REFERENCES org.office (code),
    employment_type text NOT NULL CHECK (employment_type IN ('regular', 'contract')),
    joined_on date NOT NULL,
    left_on date,
    status text NOT NULL CHECK (status IN ('active', 'suspended', 'left')),
    manager_code text REFERENCES employee.employee (code) DEFERRABLE INITIALLY DEFERRED,
    CHECK (manager_code IS DISTINCT FROM code),
    CHECK ((status = 'left') = (left_on IS NOT NULL)),
    CHECK (left_on IS NULL OR left_on > joined_on),
    CHECK (birth_date < joined_on)
);
ALTER TABLE org.department ADD FOREIGN KEY (head_code)
    REFERENCES employee.employee (code) DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE employee.job_history (
    id uuid PRIMARY KEY,
    employee_code text NOT NULL REFERENCES employee.employee (code),
    seq smallint NOT NULL CHECK (seq >= 1),
    event text NOT NULL CHECK (event IN ('joined', 'transfer', 'promotion')),
    effective_from date NOT NULL,
    effective_to date,
    department_code text NOT NULL REFERENCES org.department (code),
    designation_code text NOT NULL REFERENCES org.designation (code),
    grade_code text NOT NULL REFERENCES org.grade (code),
    office_code text NOT NULL REFERENCES org.office (code),
    UNIQUE (employee_code, seq),
    CHECK (effective_to IS NULL OR effective_to >= effective_from),
    CHECK ((seq = 1) = (event = 'joined'))
);

CREATE TABLE leave.leave_type (
    code text PRIMARY KEY,
    name text NOT NULL UNIQUE,
    days_per_year smallint NOT NULL CHECK (days_per_year >= 0),
    max_accumulation smallint CHECK (max_accumulation > 0),
    regular boolean NOT NULL,
    contract boolean NOT NULL,
    per_event_days smallint NOT NULL CHECK (per_event_days >= 0),
    accrual text NOT NULL
        CHECK (accrual IN ('monthly', 'half-yearly', 'yearly', 'per-event', 'holiday-work')),
    lapses_at_year_end boolean NOT NULL,
    max_days_at_a_time smallint,
    valid_days smallint,
    gender text CHECK (gender IN ('M', 'F')),
    note text NOT NULL
);
CREATE TABLE leave.eligibility_rule (
    leave_code text NOT NULL REFERENCES leave.leave_type (code),
    employment_type text NOT NULL CHECK (employment_type IN ('regular', 'contract')),
    min_days_worked smallint,
    window_months smallint,
    full_entitlement_children smallint,
    full_days smallint NOT NULL,
    reduced_days smallint,
    within_months_of_event smallint,
    PRIMARY KEY (leave_code, employment_type),
    CHECK ((min_days_worked IS NULL) = (window_months IS NULL))
);
CREATE TABLE leave.credit (
    id uuid PRIMARY KEY,
    employee_code text NOT NULL REFERENCES employee.employee (code),
    leave_code text NOT NULL REFERENCES leave.leave_type (code),
    credited_at timestamptz NOT NULL,
    days numeric(5, 1) NOT NULL CHECK (days > 0),
    kind text NOT NULL CHECK (kind IN ('accrual', 'holiday_work'))
);
CREATE TABLE leave.balance (
    employee_code text NOT NULL REFERENCES employee.employee (code),
    year smallint NOT NULL,
    leave_code text NOT NULL REFERENCES leave.leave_type (code),
    opening numeric(6, 1) NOT NULL CHECK (opening >= 0),
    accrued numeric(6, 1) NOT NULL CHECK (accrued >= 0),
    availed numeric(6, 1) NOT NULL CHECK (availed >= 0),
    lapsed numeric(6, 1) NOT NULL CHECK (lapsed >= 0),
    closing numeric(6, 1) NOT NULL CHECK (closing >= 0),
    as_of timestamptz NOT NULL,
    PRIMARY KEY (employee_code, year, leave_code),
    CHECK (closing = opening + accrued - availed - lapsed)
);
CREATE TABLE leave.application (
    id uuid PRIMARY KEY,
    application_no text NOT NULL UNIQUE,
    employee_code text NOT NULL REFERENCES employee.employee (code),
    leave_code text NOT NULL REFERENCES leave.leave_type (code),
    from_date date NOT NULL,
    to_date date NOT NULL,
    days numeric(5, 1) NOT NULL CHECK (days > 0),
    status text NOT NULL CHECK (status IN ('applied', 'approved', 'rejected', 'cancelled')),
    applied_at timestamptz NOT NULL,
    decided_at timestamptz,
    approver_code text NOT NULL REFERENCES employee.employee (code),
    reason text NOT NULL,
    event_date date,
    child_order smallint CHECK (child_order >= 1),
    qualifying_days_worked smallint,
    CHECK (to_date >= from_date),
    CHECK ((status = 'applied') = (decided_at IS NULL)),
    CHECK (decided_at IS NULL OR decided_at > applied_at),
    CHECK (approver_code <> employee_code)
);
"""

INDEXES = """
SET CONSTRAINTS ALL IMMEDIATE;
CREATE INDEX employee_department ON employee.employee (department_code);
CREATE INDEX employee_manager ON employee.employee (manager_code);
CREATE INDEX job_history_employee ON employee.job_history (employee_code, effective_from);
CREATE INDEX credit_employee ON leave.credit (employee_code, leave_code, credited_at);
CREATE INDEX application_employee ON leave.application (employee_code, from_date);
CREATE INDEX application_applied ON leave.application (applied_at);
CREATE INDEX application_status ON leave.application (status) WHERE status = 'applied';
ANALYZE;
"""

# What a connector may read. Explicit column lists: personal data never reaches ``api`` (I-6).
DIRECTORY_COLUMNS = (
    "code", "display_name", "department_code", "department_name", "designation_code",
    "designation", "grade_code", "office_code", "office_name", "employment_type", "status",
    "manager_code", "official_email", "joined_on", "left_on",
)  # fmt: skip
APPLICATION_COLUMNS = (
    "id", "application_no", "employee_code", "leave_code", "from_date", "to_date", "days",
    "status", "applied_at", "decided_at", "approver_code", "qualifying_days_worked",
)  # fmt: skip
RAW_ONLY = (
    "aadhaar", "birth_date", "personal_mobile", "home_address", "gender", "given_name", "surname",
    "reason", "event_date", "child_order", "languages",
)  # fmt: skip

VIEWS = """
CREATE VIEW api.grade AS SELECT code, rank, cadre FROM org.grade;
CREATE VIEW api.department AS SELECT code, name, head_code FROM org.department;
CREATE VIEW api.office AS
    SELECT code, name, level, parent_code, division_code, town FROM org.office;
CREATE VIEW api.designation AS
    SELECT code, title, department_code, grade_code, office_level, employment_type
    FROM org.designation;
CREATE VIEW api.employee_directory AS
    SELECT e.code, e.given_name || ' ' || e.surname AS display_name, e.department_code,
           d.name AS department_name, e.designation_code, g.title AS designation, e.grade_code,
           e.office_code, o.name AS office_name, e.employment_type, e.status, e.manager_code,
           e.official_email, e.joined_on, e.left_on
    FROM employee.employee e
    JOIN org.department d ON d.code = e.department_code
    JOIN org.designation g ON g.code = e.designation_code
    JOIN org.office o ON o.code = e.office_code;
CREATE VIEW api.leave_type AS
    SELECT code, name, days_per_year, max_accumulation, regular, contract, per_event_days,
           accrual, lapses_at_year_end, max_days_at_a_time, valid_days, note
    FROM leave.leave_type;
CREATE VIEW api.leave_eligibility_rule AS SELECT * FROM leave.eligibility_rule;
CREATE VIEW api.leave_balance AS
    SELECT employee_code, year, leave_code, opening, accrued, availed, lapsed, closing, as_of
    FROM leave.balance;
CREATE VIEW api.leave_application AS
    SELECT id, application_no, employee_code, leave_code, from_date, to_date, days, status,
           applied_at, decided_at, approver_code, qualifying_days_worked
    FROM leave.application;
"""

APP_TABLE_COLUMNS = (
    "id", "application_no", "employee_code", "leave_code", "from_date", "to_date", "days",
    "status", "applied_at", "decided_at", "approver_code", "reason", "event_date", "child_order",
    "qualifying_days_worked",
)  # fmt: skip


def _columns(cls: type[Any]) -> tuple[str, ...]:
    return tuple(f.name for f in dataclasses.fields(cls))


def _cell(value: object) -> object:
    """Tuples (languages) go to Postgres arrays as lists."""
    return list(cast("tuple[object, ...]", value)) if isinstance(value, tuple) else value


def _rows(items: Iterable[object], columns: Sequence[str]) -> Iterator[tuple[object, ...]]:
    for item in items:
        yield tuple(_cell(getattr(item, c)) for c in columns)


def _application_row(a: model.Application, until: datetime) -> tuple[object, ...]:
    decided = a.decided_at if a.decided_at < until else None
    return (
        a.id, a.application_no, a.employee_code, a.leave_code, a.from_date, a.to_date, a.days,
        a.status_at(until), a.applied_at, decided, a.approver_code, a.reason, a.event_date,
        a.child_order, a.qualifying_days_worked,
    )  # fmt: skip


def _copy(conn: psycopg.Connection, table: str, cls: type[Any], items: Iterable[object]) -> int:
    columns = _columns(cls)
    return db.copy_rows(conn, table, columns, _rows(items, columns))


def build(world: World, *, until: datetime) -> dict[str, int]:
    """Create the schemas and load every event before ``until``. Returns row counts by table."""
    book = model.leave_book(world)
    counts: dict[str, int] = {}
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        conn.execute(DDL)
        tables: list[tuple[str, type[Any], Iterable[object]]] = [
            ("org.grade", model.Grade, model.grades(world)),
            ("org.department", model.Department, model.departments(world)),
            ("org.office", model.Office, model.offices(world)),
            ("org.designation", model.Designation, model.designations(world)),
            ("employee.employee", model.EmployeeRecord, model.employee_records(world, until)),
            ("employee.job_history", model.Posting, model.job_history(world, until)),
            ("leave.leave_type", model.LeaveTypeRow, model.leave_type_rows()),
            ("leave.eligibility_rule", model.EligibilityRule, model.eligibility_rules()),
            ("leave.credit", model.Credit, (c for c in book.credits if c.credited_at < until)),
            ("leave.balance", model.Balance, model.balances_at(world, book, until)),
        ]
        for table, cls, items in tables:
            counts[table] = _copy(conn, table, cls, items)
        apps = (_application_row(a, until) for a in book.applications if a.applied_at < until)
        counts["leave.application"] = db.copy_rows(
            conn, "leave.application", APP_TABLE_COLUMNS, apps
        )
        conn.execute(INDEXES)
        conn.execute(VIEWS)
        conn.execute(db.META_DDL)
        db.set_meta(conn, "loaded_until", until.isoformat())
        db.grant_reader(conn, DATABASE)
    return counts


_UPSERT_APPLICATION = sql.SQL(
    "INSERT INTO leave.application ({}) VALUES ({}) ON CONFLICT (id) DO UPDATE "
    "SET status = EXCLUDED.status, decided_at = EXCLUDED.decided_at "
    "WHERE (application.status, application.decided_at) "
    "IS DISTINCT FROM (EXCLUDED.status, EXCLUDED.decided_at)"
).format(
    sql.SQL(", ").join(sql.Identifier(c) for c in APP_TABLE_COLUMNS),
    sql.SQL(", ").join(sql.Placeholder() for _ in APP_TABLE_COLUMNS),
)


def advance(world: World, *, since: datetime, until: datetime) -> dict[str, int]:
    """Live feed: events in ``[since, until)``; state changes applied. Idempotent per window."""
    book = model.leave_book(world)
    counts = {"leave.application": 0, "leave.credit": 0, "employee.employee": 0}
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        for a in book.applications:
            touched = since <= a.applied_at < until or (
                a.applied_at < since <= a.decided_at < until
            )
            if touched:
                cur = conn.execute(_UPSERT_APPLICATION, _application_row(a, until))
                counts["leave.application"] += cur.rowcount
        for c in book.credits:
            if since <= c.credited_at < until:
                cur = conn.execute(
                    "INSERT INTO leave.credit (id, employee_code, leave_code, credited_at, days, "
                    "kind) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                    (c.id, c.employee_code, c.leave_code, c.credited_at, c.days, c.kind),
                )
                counts["leave.credit"] += cur.rowcount
        for e in world.staff:
            gone = model.left_at(e)
            if e.left is not None and gone is not None and since <= gone < until:
                cur = conn.execute(
                    "UPDATE employee.employee SET status = 'left', left_on = %s "
                    "WHERE code = %s AND status <> 'left'",
                    (e.left, e.code),
                )
                counts["employee.employee"] += cur.rowcount
                conn.execute(
                    "UPDATE employee.job_history SET effective_to = %s - 1 "
                    "WHERE employee_code = %s AND effective_to IS NULL",
                    (e.left, e.code),
                )
        conn.execute("DELETE FROM leave.balance")
        counts["leave.balance"] = _copy(
            conn, "leave.balance", model.Balance, model.balances_at(world, book, until)
        )
        db.set_meta(conn, "loaded_until", until.isoformat())
    return counts


# ----------------------------------------------------------------------------- answer keys


def _plain(value: object) -> object:
    """JSON-safe: numbers as int or float, dates as ISO strings."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, date):  # datetime too
        return value.isoformat()
    return value


def _records(
    conn: psycopg.Connection, query: LiteralString, params: Sequence[object] = ()
) -> list[dict[str, object]]:
    cur = conn.execute(query, params)
    names = [d.name for d in cur.description or ()]
    return [{n: _plain(v) for n, v in zip(names, row, strict=True)} for row in cur.fetchall()]


def answer_keys(world: World) -> dict[str, object]:
    """Facts for the example cases, computed by SQL on the loaded database."""
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        conn.execute("SET TIME ZONE 'Asia/Kolkata'")  # report times in IST, like the world
        ml = _records(
            conn,
            "SELECT t.code, t.name, t.per_event_days, t.per_event_days / 7 AS weeks, t.contract, "
            "t.note, r.min_days_worked, r.window_months, r.full_entitlement_children, "
            "r.reduced_days, r.reduced_days / 7 AS reduced_weeks FROM leave.leave_type t "
            "JOIN leave.eligibility_rule r ON r.leave_code = t.code "
            "WHERE t.code = 'ML' AND r.employment_type = 'contract'",
        )
        cases = _records(
            conn,
            "SELECT a.application_no, a.employee_code, a.status, a.from_date, a.to_date, a.days, "
            "a.qualifying_days_worked, a.qualifying_days_worked >= r.min_days_worked AS qualifies "
            "FROM leave.application a JOIN employee.employee e ON e.code = a.employee_code "
            "JOIN leave.eligibility_rule r ON r.leave_code = a.leave_code "
            "AND r.employment_type = e.employment_type "
            "WHERE a.leave_code = 'ML' AND e.employment_type = 'contract' ORDER BY a.applied_at",
        )
        types = _records(
            conn,
            "SELECT code, name, days_per_year, max_accumulation, accrual, lapses_at_year_end, "
            "regular, contract, per_event_days, max_days_at_a_time, valid_days, gender "
            "FROM leave.leave_type ORDER BY code",
        )
        headcount = _records(
            conn,
            "SELECT d.code AS department, e.status, count(*) AS n FROM employee.employee e "
            "JOIN org.department d ON d.code = e.department_code GROUP BY 1, 2 ORDER BY 1, 2",
        )
        samples = _records(
            conn,
            "SELECT b.employee_code, b.year, b.opening, b.accrued, b.availed, b.lapsed, "
            "b.closing, b.as_of FROM leave.balance b "
            "JOIN employee.employee e ON e.code = b.employee_code "
            "WHERE b.leave_code = 'EL' AND e.status = 'active' "
            "AND b.year = (SELECT max(year) FROM leave.balance) "
            "ORDER BY md5(b.employee_code || %s) LIMIT 5",
            (str(world.config.seed),),
        )
    by_department: dict[str, dict[str, object]] = {}
    for row in headcount:
        by_department.setdefault(str(row["department"]), {})[str(row["status"])] = row["n"]
    rule = ml[0] if ml else {}
    return {
        "EX-01": {**rule, "contract_cases": cases},
        "EX-02": {"leave_types": types},
        "headcount_by_department_status": by_department,
        "el_balance_samples": samples,
    }


# ----------------------------------------------------------------------------- checks

_ZERO_CHECKS: tuple[tuple[str, LiteralString], ...] = (
    (
        "unvalidated constraints",
        "SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
        "WHERE n.nspname IN ('org', 'employee', 'leave') AND NOT c.convalidated",
    ),
    (
        "manager, approver or head missing",
        "SELECT (SELECT count(*) FROM employee.employee e WHERE e.manager_code IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM employee.employee m WHERE m.code = e.manager_code)) + "
        "(SELECT count(*) FROM leave.application a WHERE NOT EXISTS "
        "(SELECT 1 FROM employee.employee m WHERE m.code = a.approver_code)) + "
        "(SELECT count(*) FROM org.department d WHERE NOT EXISTS "
        "(SELECT 1 FROM employee.employee m WHERE m.code = d.head_code))",
    ),
    (
        "approver is not the manager",
        "SELECT count(*) FROM leave.application a JOIN employee.employee e "
        "ON e.code = a.employee_code WHERE a.approver_code IS DISTINCT FROM e.manager_code",
    ),
    (
        "negative balances",
        "SELECT count(*) FROM leave.balance WHERE least(opening, accrued, availed, lapsed, "
        "closing) < 0",
    ),
    (
        "availed differs from approved applications",
        "WITH used AS (SELECT employee_code, leave_code, extract(year FROM decided_at AT TIME "
        "ZONE 'Asia/Kolkata')::int AS year, sum(days) AS days FROM leave.application "
        "WHERE status = 'approved' AND leave_code IN (SELECT code FROM leave.leave_type "
        "WHERE accrual <> 'per-event') GROUP BY 1, 2, 3) "
        "SELECT count(*) FROM leave.balance b FULL JOIN used u "
        "USING (employee_code, leave_code, year) "
        "WHERE coalesce(b.availed, -1) <> coalesce(u.days, 0)",
    ),
    (
        "accrued differs from credits",
        "WITH c AS (SELECT employee_code, leave_code, extract(year FROM credited_at AT TIME "
        "ZONE 'Asia/Kolkata')::int AS year, sum(days) AS days FROM leave.credit GROUP BY 1, 2, 3) "
        "SELECT count(*) FROM leave.balance b FULL JOIN c USING (employee_code, leave_code, year) "
        "WHERE coalesce(b.accrued, -1) <> coalesce(c.days, 0)",
    ),
    (
        "approved leave beyond balance or accumulation",
        "SELECT count(*) FROM leave.balance b JOIN leave.leave_type t ON t.code = b.leave_code "
        "WHERE b.availed > b.opening + b.accrued OR b.closing > coalesce(t.max_accumulation, "
        "b.closing)",
    ),
    (
        "carry-forward breaks between years",
        "SELECT count(*) FROM leave.balance b JOIN leave.balance p ON p.employee_code = "
        "b.employee_code AND p.leave_code = b.leave_code AND p.year = b.year - 1 "
        "WHERE b.opening <> p.closing",
    ),
    (
        "leave type not allowed for employment type or gender",
        "SELECT (SELECT count(*) FROM leave.balance b JOIN employee.employee e ON e.code = "
        "b.employee_code JOIN leave.leave_type t ON t.code = b.leave_code "
        "WHERE NOT CASE e.employment_type WHEN 'contract' THEN t.contract ELSE t.regular END) + "
        "(SELECT count(*) FROM leave.application a JOIN employee.employee e ON e.code = "
        "a.employee_code JOIN leave.leave_type t ON t.code = a.leave_code "
        "WHERE NOT CASE e.employment_type WHEN 'contract' THEN t.contract ELSE t.regular END "
        "OR (t.gender IS NOT NULL AND t.gender <> e.gender))",
    ),
    (
        "contract staff with EL",
        "SELECT (SELECT count(*) FROM leave.balance b JOIN employee.employee e "
        "ON e.code = b.employee_code WHERE e.employment_type = 'contract' "
        "AND b.leave_code = 'EL') + (SELECT count(*) FROM leave.application a "
        "JOIN employee.employee e ON e.code = a.employee_code "
        "WHERE e.employment_type = 'contract' AND a.leave_code = 'EL')",
    ),
    (
        "maternity outside the rule",
        "SELECT count(*) FROM leave.application a JOIN employee.employee e "
        "ON e.code = a.employee_code JOIN leave.eligibility_rule r ON r.leave_code = a.leave_code "
        "AND r.employment_type = e.employment_type WHERE a.leave_code = 'ML' AND ("
        "a.days NOT IN (r.full_days, r.reduced_days) "
        "OR (a.days = r.full_days) <> (a.child_order <= r.full_entitlement_children) "
        "OR a.status = 'approved' AND a.qualifying_days_worked < r.min_days_worked "
        "OR a.status = 'rejected' AND coalesce(a.qualifying_days_worked >= r.min_days_worked, "
        "true))",
    ),
    (
        "paternity outside the rule",
        "SELECT count(*) FROM leave.application a JOIN employee.employee e "
        "ON e.code = a.employee_code JOIN leave.eligibility_rule r ON r.leave_code = a.leave_code "
        "AND r.employment_type = e.employment_type WHERE a.leave_code = 'PTL' AND ("
        "a.days > r.full_days OR a.from_date < a.event_date "
        "OR a.from_date > a.event_date + make_interval(months => r.within_months_of_event))",
    ),
    (
        "spell longer than allowed at a time",
        "SELECT count(*) FROM leave.application a JOIN leave.leave_type t "
        "ON t.code = a.leave_code WHERE a.days > t.max_days_at_a_time",
    ),
    (
        "overlapping leave",
        "SELECT count(*) FROM leave.application a JOIN leave.application b "
        "ON a.employee_code = b.employee_code AND a.id < b.id "
        "AND daterange(a.from_date, a.to_date, '[]') && daterange(b.from_date, b.to_date, '[]') "
        "WHERE a.status IN ('applied', 'approved') AND b.status IN ('applied', 'approved')",
    ),
    (
        "leave outside employment",
        "SELECT count(*) FROM leave.application a JOIN employee.employee e "
        "ON e.code = a.employee_code WHERE a.from_date < e.joined_on "
        "OR a.to_date >= e.left_on",
    ),
    (
        "job history inconsistent with the current posting",
        "SELECT count(*) FROM employee.employee e LEFT JOIN LATERAL (SELECT * FROM "
        "employee.job_history h WHERE h.employee_code = e.code ORDER BY seq DESC LIMIT 1) last "
        "ON true LEFT JOIN employee.job_history first ON first.employee_code = e.code "
        "AND first.seq = 1 WHERE last.designation_code IS DISTINCT FROM e.designation_code "
        "OR last.office_code IS DISTINCT FROM e.office_code "
        "OR first.effective_from IS DISTINCT FROM e.joined_on "
        "OR (e.left_on IS NULL) <> (last.effective_to IS NULL)",
    ),
    (
        "job history gaps",
        "SELECT count(*) FROM employee.job_history h JOIN employee.job_history n "
        "ON n.employee_code = h.employee_code AND n.seq = h.seq + 1 "
        "WHERE h.effective_to IS DISTINCT FROM n.effective_from - 1 "
        "OR (n.event = 'promotion') <> ((SELECT rank FROM org.grade WHERE code = n.grade_code) > "
        "(SELECT rank FROM org.grade WHERE code = h.grade_code))",
    ),
    (
        "api columns with personal data",
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'api' "
        "AND column_name ~ '(aadhaar|birth|mobile|phone|address|gender|reason|salary|pay)'",
    ),
)

_PATTERN = "(^|[^0-9])(9999[0-9]{8}|99990[0-9]{5})([^0-9]|$)"  # world/ids.py Aadhaar, mobile


def _reader_issues(conn: psycopg.Connection) -> list[str]:
    issues: list[str] = []
    raw = conn.execute(
        "SELECT schemaname, tablename FROM pg_tables WHERE schemaname = ANY(%s)",
        (list(RAW_SCHEMAS),),
    ).fetchall()
    views = conn.execute("SELECT viewname FROM pg_views WHERE schemaname = 'api'").fetchall()
    with psycopg.connect(db.sources_reader_dsn(DATABASE), autocommit=True) as reader:
        for schema, table in raw:
            try:
                reader.execute(
                    sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(schema, table))
                )
            except errors.InsufficientPrivilege:
                continue
            issues.append(f"reader can read {schema}.{table}")
        for (view,) in views:
            hits = reader.execute(
                sql.SQL("SELECT count(*) FROM {} t WHERE t::text ~ %s").format(
                    sql.Identifier("api", view)
                ),
                (_PATTERN,),
            ).fetchone()
            if hits is None or hits[0]:
                issues.append(f"api.{view} shows an Aadhaar or mobile number")
    return issues


def check() -> list[str]:
    """Consistency checks by SQL on the loaded database. ``[]`` means clean."""
    issues: list[str] = []
    with psycopg.connect(db.sources_admin_dsn(DATABASE)) as conn:
        for label, query in _ZERO_CHECKS:
            row = conn.execute(query).fetchone()
            if row is None or row[0]:
                issues.append(f"{label}: {None if row is None else row[0]}")
        empty = conn.execute(
            "SELECT count(*) FILTER (WHERE n = 0) FROM (SELECT count(*) AS n "
            "FROM leave.application UNION ALL SELECT count(*) FROM leave.balance "
            "UNION ALL SELECT count(*) FROM employee.employee) t"
        ).fetchone()
        if empty is None or empty[0]:
            issues.append("a core table is empty")
        issues += _reader_issues(conn)
    return issues
