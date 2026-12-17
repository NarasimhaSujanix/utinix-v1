"""TrueRead DDL. Tables are created bare, loaded with COPY, then constrained and indexed.

Raw schemas (``field``, ``reading``, ``qc``) are readable only by the owner. The ``api`` schema
holds masked views (I-6): a consumer number appears only as its last four digits.
"""

from __future__ import annotations

from utinix_synth.trueread import rows

COLUMNS: dict[str, tuple[str, ...]] = {
    "field.readers": rows.ReaderRow._fields,
    "field.handhelds": rows.HandheldRow._fields,
    "field.routes": rows.RouteRow._fields,
    "field.meters": rows.MeterRow._fields,
    "reading.cycles": rows.CycleRow._fields,
    "reading.readings": rows.ReadingRow._fields,
    "qc.reviews": rows.ReviewRow._fields,
}

TABLES = """
CREATE SCHEMA field;
CREATE SCHEMA reading;
CREATE SCHEMA qc;
CREATE SCHEMA api;

CREATE TABLE field.readers (
    user_id uuid NOT NULL,
    employee_code text NOT NULL,
    name text NOT NULL,
    role text NOT NULL,
    division text,
    office text NOT NULL,
    status text NOT NULL,
    handheld_serial text
);
CREATE TABLE field.handhelds (
    serial text NOT NULL,
    vendor text,
    model text NOT NULL,
    firmware text NOT NULL,
    ocr_model_version text NOT NULL,
    po_no text,
    delivered_on date NOT NULL,
    status text NOT NULL,
    assigned_reader text,
    assigned_on date
);
CREATE TABLE field.routes (
    code text NOT NULL,
    section text NOT NULL,
    division text NOT NULL,
    reader_code text NOT NULL,
    reading_day int NOT NULL,
    size int NOT NULL
);
CREATE TABLE field.meters (
    serial text NOT NULL,
    consumer_number text NOT NULL,
    route_code text NOT NULL,
    seq int NOT NULL,
    meter_type text NOT NULL,
    latitude numeric(9, 6) NOT NULL,
    longitude numeric(9, 6) NOT NULL,
    installed_on date NOT NULL
);
CREATE TABLE reading.cycles (
    cycle_id uuid NOT NULL,
    route_code text NOT NULL,
    reading_month date NOT NULL,
    consumption_month date NOT NULL,
    scheduled_start timestamptz NOT NULL,
    planned_finish timestamptz NOT NULL,
    actual_start timestamptz,
    actual_finish timestamptz,
    status text NOT NULL,
    days_behind int NOT NULL,
    meters_planned int NOT NULL
);
CREATE TABLE reading.readings (
    reading_id uuid NOT NULL,
    meter_serial text NOT NULL,
    consumer_number text NOT NULL,
    route_code text NOT NULL,
    cycle_id uuid NOT NULL,
    reading_month date NOT NULL,
    consumption_month date NOT NULL,
    reader_code text NOT NULL,
    scheduled_at timestamptz NOT NULL,
    taken_at timestamptz,
    recorded_at timestamptz NOT NULL,
    status text NOT NULL,
    status_text text NOT NULL,
    register_prev int NOT NULL,
    register_curr int,
    reader_entry int,
    ocr_value int,
    ocr_confidence numeric(4, 3),
    ocr_model text,
    photo_key text,
    accepted_value int,
    consumption int,
    needs_review boolean NOT NULL
);
CREATE TABLE qc.reviews (
    review_id uuid NOT NULL,
    reading_id uuid NOT NULL,
    reason text NOT NULL,
    queued_at timestamptz NOT NULL,
    status text NOT NULL,
    reviewer_code text,
    reviewed_at timestamptz,
    outcome text
);
"""

CONSTRAINTS = """
ALTER TABLE field.readers ADD PRIMARY KEY (employee_code),
    ADD UNIQUE (user_id),
    ADD CHECK (role IN ('reader', 'supervisor')),
    ADD CHECK (status IN ('active', 'disabled'));
ALTER TABLE field.handhelds ADD PRIMARY KEY (serial),
    ADD CHECK (status IN ('issued', 'in_store', 'returned')),
    ADD CHECK ((status = 'issued') = (assigned_reader IS NOT NULL));
ALTER TABLE field.routes ADD PRIMARY KEY (code),
    ADD CHECK (reading_day BETWEEN 1 AND 28);
ALTER TABLE field.meters ADD PRIMARY KEY (serial),
    ADD UNIQUE (consumer_number),
    ADD UNIQUE (route_code, seq);
ALTER TABLE reading.cycles ADD PRIMARY KEY (cycle_id),
    ADD UNIQUE (route_code, reading_month),
    ADD CHECK (status IN ('planned', 'in_progress', 'completed', 'behind_schedule')),
    ADD CHECK (days_behind >= 0);
ALTER TABLE reading.readings ADD PRIMARY KEY (reading_id),
    ADD UNIQUE (meter_serial, reading_month),
    ADD CHECK (status IN ('OK', 'DL', 'MD', 'ND', 'NR')),
    ADD CHECK (consumption >= 0),
    ADD CHECK ((status = 'OK') = (accepted_value IS NOT NULL)),
    ADD CHECK ((status = 'NR') = (taken_at IS NULL));
ALTER TABLE qc.reviews ADD PRIMARY KEY (review_id),
    ADD UNIQUE (reading_id),
    ADD CHECK (reason IN ('low_confidence', 'entry_mismatch', 'low_confidence_and_mismatch',
                          'qc_sample')),
    ADD CHECK (status IN ('pending', 'done')),
    ADD CHECK (outcome IN ('ocr_correct', 'reader_correct', 'both_wrong', 'photo_unreadable')),
    ADD CHECK ((status = 'done') = (outcome IS NOT NULL AND reviewed_at IS NOT NULL
                                    AND reviewer_code IS NOT NULL));

ALTER TABLE field.readers ADD CONSTRAINT readers_handheld_fk
    FOREIGN KEY (handheld_serial) REFERENCES field.handhelds (serial);
ALTER TABLE field.handhelds ADD CONSTRAINT handhelds_reader_fk
    FOREIGN KEY (assigned_reader) REFERENCES field.readers (employee_code);
ALTER TABLE field.routes ADD CONSTRAINT routes_reader_fk
    FOREIGN KEY (reader_code) REFERENCES field.readers (employee_code);
ALTER TABLE field.meters ADD CONSTRAINT meters_route_fk
    FOREIGN KEY (route_code) REFERENCES field.routes (code);
ALTER TABLE reading.cycles ADD CONSTRAINT cycles_route_fk
    FOREIGN KEY (route_code) REFERENCES field.routes (code);
ALTER TABLE reading.readings ADD CONSTRAINT readings_meter_fk
    FOREIGN KEY (meter_serial) REFERENCES field.meters (serial);
ALTER TABLE reading.readings ADD CONSTRAINT readings_cycle_fk
    FOREIGN KEY (cycle_id) REFERENCES reading.cycles (cycle_id);
ALTER TABLE reading.readings ADD CONSTRAINT readings_reader_fk
    FOREIGN KEY (reader_code) REFERENCES field.readers (employee_code);
ALTER TABLE qc.reviews ADD CONSTRAINT reviews_reading_fk
    FOREIGN KEY (reading_id) REFERENCES reading.readings (reading_id);
ALTER TABLE qc.reviews ADD CONSTRAINT reviews_reviewer_fk
    FOREIGN KEY (reviewer_code) REFERENCES field.readers (employee_code);
"""

FOREIGN_KEYS = (
    "readers_handheld_fk",
    "handhelds_reader_fk",
    "routes_reader_fk",
    "meters_route_fk",
    "cycles_route_fk",
    "readings_meter_fk",
    "readings_cycle_fk",
    "readings_reader_fk",
    "reviews_reading_fk",
    "reviews_reviewer_fk",
)

INDEXES = """
CREATE INDEX readings_cycle_idx ON reading.readings (cycle_id);
CREATE INDEX readings_route_month_idx ON reading.readings (route_code, reading_month);
CREATE INDEX readings_month_idx ON reading.readings (reading_month);
CREATE INDEX readings_taken_idx ON reading.readings (taken_at);
CREATE INDEX readings_reader_idx ON reading.readings (reader_code, reading_month);
CREATE INDEX reviews_status_idx ON qc.reviews (status, queued_at);
CREATE INDEX cycles_status_idx ON reading.cycles (status);
ANALYZE;
"""

# Masked: consumer numbers appear only as their last four digits (I-6); no names anywhere.
VIEWS = """
CREATE VIEW api.readings AS
SELECT r.reading_id, right(r.consumer_number, 4) AS consumer_last4, r.meter_serial,
       r.route_code, rt.section, rt.division, r.reading_month, r.consumption_month,
       r.reader_code, r.scheduled_at, r.taken_at, r.status, r.status_text, r.register_prev,
       r.accepted_value, r.reader_entry, r.ocr_value, r.ocr_confidence, r.ocr_model,
       r.photo_key, r.consumption, r.needs_review, q.status AS review_status, q.outcome
FROM reading.readings r
JOIN field.routes rt ON rt.code = r.route_code
LEFT JOIN qc.reviews q ON q.reading_id = r.reading_id;

CREATE VIEW api.cycle_status AS
SELECT c.cycle_id, c.route_code, rt.section, rt.division, rt.reader_code, c.reading_month,
       c.consumption_month, c.scheduled_start, c.planned_finish, c.actual_start,
       c.actual_finish, c.status, c.days_behind, c.meters_planned,
       coalesce(n.visited, 0) AS meters_visited, coalesce(n.ok, 0) AS ok_readings
FROM reading.cycles c
JOIN field.routes rt ON rt.code = c.route_code
LEFT JOIN (
    SELECT cycle_id, count(*) FILTER (WHERE taken_at IS NOT NULL) AS visited,
           count(*) FILTER (WHERE status = 'OK') AS ok
    FROM reading.readings GROUP BY cycle_id
) n ON n.cycle_id = c.cycle_id;

CREATE VIEW api.daily_progress AS
SELECT d.route_code, rt.division, d.reading_month, d.day, d.visits, d.ok_readings,
       d.exceptions, sum(d.visits) OVER w AS cumulative_visits, c.meters_planned,
       round(100.0 * sum(d.visits) OVER w / nullif(c.meters_planned, 0), 1) AS pct_complete
FROM (
    SELECT route_code, cycle_id, reading_month,
           (taken_at AT TIME ZONE 'Asia/Kolkata')::date AS day, count(*) AS visits,
           count(*) FILTER (WHERE status = 'OK') AS ok_readings,
           count(*) FILTER (WHERE status <> 'OK') AS exceptions
    FROM reading.readings WHERE taken_at IS NOT NULL
    GROUP BY route_code, cycle_id, reading_month, 4
) d
JOIN reading.cycles c ON c.cycle_id = d.cycle_id
JOIN field.routes rt ON rt.code = d.route_code
WINDOW w AS (PARTITION BY d.cycle_id ORDER BY d.day);

CREATE VIEW api.ocr_accuracy_monthly AS
SELECT reading_month, count(*) AS ok_readings,
       count(*) FILTER (WHERE ocr_value = accepted_value) AS ocr_matches,
       round(count(*) FILTER (WHERE ocr_value = accepted_value)::numeric / count(*), 4)
           AS accuracy,
       round(count(*) FILTER (WHERE reader_entry = accepted_value)::numeric / count(*), 4)
           AS reader_accuracy,
       round(avg(ocr_confidence), 3) AS mean_confidence,
       string_agg(DISTINCT ocr_model, ', ' ORDER BY ocr_model) AS ocr_models
FROM reading.readings WHERE status = 'OK'
GROUP BY reading_month;

CREATE VIEW api.exceptions_by_type AS
SELECT x.reading_month, rt.division, x.exception_type, x.description, count(*) AS readings
FROM (
    SELECT reading_month, route_code, status AS exception_type, status_text AS description
    FROM reading.readings WHERE status <> 'OK'
    UNION ALL
    SELECT reading_month, route_code, 'ZERO', 'Zero consumption'
    FROM reading.readings WHERE status = 'OK' AND consumption = 0
    UNION ALL
    SELECT reading_month, route_code, 'MISMATCH', 'Reader entry differs from OCR'
    FROM reading.readings WHERE status = 'OK' AND reader_entry <> ocr_value
) x
JOIN field.routes rt ON rt.code = x.route_code
GROUP BY x.reading_month, rt.division, x.exception_type, x.description;

CREATE VIEW api.reader_productivity AS
SELECT r.reader_code, u.division, r.reading_month, count(*) AS visits,
       count(*) FILTER (WHERE r.status = 'OK') AS ok_readings,
       count(*) FILTER (WHERE r.status <> 'OK') AS exceptions,
       count(DISTINCT (r.taken_at AT TIME ZONE 'Asia/Kolkata')::date) AS active_days,
       round(count(*)::numeric
             / nullif(count(DISTINCT (r.taken_at AT TIME ZONE 'Asia/Kolkata')::date), 0), 1)
           AS visits_per_day,
       round(count(*) FILTER (WHERE r.reader_entry = r.accepted_value)::numeric
             / nullif(count(*) FILTER (WHERE r.status = 'OK'), 0), 4) AS entry_accuracy
FROM reading.readings r
JOIN field.readers u ON u.employee_code = r.reader_code
WHERE r.taken_at IS NOT NULL
GROUP BY r.reader_code, u.division, r.reading_month;

CREATE VIEW api.review_queue AS
SELECT q.review_id, q.reading_id, r.meter_serial, r.route_code, r.reading_month, q.reason,
       q.queued_at, q.status, q.reviewer_code, q.reviewed_at, q.outcome, r.ocr_value,
       r.ocr_confidence, r.reader_entry, r.accepted_value, r.photo_key
FROM qc.reviews q JOIN reading.readings r ON r.reading_id = q.reading_id;

CREATE VIEW api.routes AS
SELECT code, section, division, reader_code, reading_day, size FROM field.routes;

CREATE VIEW api.readers AS
SELECT employee_code, role, division, office, status, handheld_serial FROM field.readers;

CREATE VIEW api.handhelds AS
SELECT serial, vendor, model, firmware, ocr_model_version, po_no, delivered_on, status,
       assigned_reader, assigned_on
FROM field.handhelds;
"""

API_VIEWS = (
    "readings",
    "cycle_status",
    "daily_progress",
    "ocr_accuracy_monthly",
    "exceptions_by_type",
    "reader_productivity",
    "review_queue",
    "routes",
    "readers",
    "handhelds",
)
RAW_TABLES = tuple(COLUMNS)
