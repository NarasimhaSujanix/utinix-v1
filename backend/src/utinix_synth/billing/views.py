"""The ``api`` schema: masked, read-only views, the only thing the reader login can select.

Masking (I-6): consumers show the name and a masked mobile only (no address, email or Aadhaar
reference); complaint text has Aadhaar and phone numbers masked inside it. Views that depend on
"today" use ``loaded_until`` from ``synth.meta``, so they move with the live feed.

AT&C: billing efficiency is the month's billed kWh over input kWh; collection efficiency is
receipts over billed amount for the trailing twelve months (cash basis), so one large account
paying late does not swing a feeder. LT feeders only: HT supply is accounted at its own meter.
"""

from __future__ import annotations

from typing import LiteralString

from psycopg import sql

from utinix_synth.billing import rules

VIEWS: tuple[LiteralString, ...] = (
    # network and tariffs
    "CREATE VIEW api.divisions AS SELECT code, circle_code, name, town, pin FROM network.divisions",
    "CREATE VIEW api.subdivisions AS SELECT * FROM network.subdivisions",
    "CREATE VIEW api.sections AS SELECT * FROM network.sections",
    "CREATE VIEW api.feeders AS SELECT * FROM network.feeders",
    "CREATE VIEW api.dtrs AS SELECT * FROM network.dtrs",
    "CREATE VIEW api.tariff_categories AS SELECT * FROM billing.tariff_categories",
    "CREATE VIEW api.tariff_orders AS SELECT * FROM billing.tariff_orders",
    """CREATE VIEW api.tariff_rates AS
    SELECT r.*, round(r.fixed_paise_per_kw / 100.0, 2) AS fixed_rupees_per_kw
    FROM billing.tariff_rates r""",
    """CREATE VIEW api.tariff_slabs AS
    SELECT s.*, round(s.paise_per_kwh / 100.0, 2) AS rupees_per_kwh FROM billing.tariff_slabs s""",
    "CREATE VIEW api.meter_rents AS SELECT * FROM billing.meter_rents",
    # AT and C loss for EX-18, EX-24
    """CREATE VIEW api.atc_loss_by_feeder_month AS
    WITH m AS (
        SELECT fe.*, f.name AS feeder_name, f.kind, f.section_code, f.division_code,
               sum(fe.billed_amount_paise) OVER w AS billed_12m,
               sum(fe.collected_amount_paise) OVER w AS collected_12m
        FROM network.feeder_energy fe JOIN network.feeders f ON f.code = fe.feeder_code
        WINDOW w AS (PARTITION BY fe.feeder_code ORDER BY fe.month
                     RANGE BETWEEN interval '11 months' PRECEDING AND CURRENT ROW))
    SELECT feeder_code, feeder_name, kind, section_code, division_code, month, input_kwh,
           billed_kwh, billed_amount_paise, round(billed_amount_paise / 100.0, 2)
               AS billed_amount_rupees,
           collected_amount_paise, round(collected_amount_paise / 100.0, 2)
               AS collected_amount_rupees,
           billed_12m AS billed_amount_12m_paise, collected_12m AS collected_amount_12m_paise,
           round(billed_kwh::numeric / nullif(input_kwh, 0), 4) AS billing_efficiency,
           round(collected_amount_paise::numeric / nullif(billed_amount_paise, 0), 4)
               AS collection_efficiency_month,
           round(collected_12m::numeric / nullif(billed_12m, 0), 4) AS collection_efficiency,
           round(1 - (billed_kwh::numeric / nullif(input_kwh, 0))
                   * (collected_12m::numeric / nullif(billed_12m, 0)), 4) AS atc_loss,
           closed_at
    FROM m""",
    """CREATE VIEW api.atc_loss_by_division_month AS
    WITH d AS (
        SELECT f.division_code, fe.month, sum(fe.input_kwh) AS input_kwh,
               sum(fe.billed_kwh) AS billed_kwh,
               sum(fe.billed_amount_paise) AS billed_amount_paise,
               sum(fe.collected_amount_paise) AS collected_amount_paise
        FROM network.feeder_energy fe JOIN network.feeders f ON f.code = fe.feeder_code
        GROUP BY f.division_code, fe.month),
    m AS (
        SELECT d.*, sum(billed_amount_paise) OVER w AS billed_12m,
               sum(collected_amount_paise) OVER w AS collected_12m
        FROM d
        WINDOW w AS (PARTITION BY division_code ORDER BY month
                     RANGE BETWEEN interval '11 months' PRECEDING AND CURRENT ROW))
    SELECT m.division_code, v.name AS division_name, m.month, m.input_kwh, m.billed_kwh,
           m.billed_amount_paise, m.collected_amount_paise,
           m.billed_12m AS billed_amount_12m_paise,
           m.collected_12m AS collected_amount_12m_paise,
           round(m.billed_kwh::numeric / nullif(m.input_kwh, 0), 4) AS billing_efficiency,
           round(m.collected_amount_paise::numeric / nullif(m.billed_amount_paise, 0), 4)
               AS collection_efficiency_month,
           round(m.collected_12m::numeric / nullif(m.billed_12m, 0), 4)
               AS collection_efficiency,
           round(1 - (m.billed_kwh::numeric / nullif(m.input_kwh, 0))
                   * (m.collected_12m::numeric / nullif(m.billed_12m, 0)), 4) AS atc_loss
    FROM m JOIN network.divisions v ON v.code = m.division_code""",
    # consumers and accounts
    """CREATE VIEW api.consumers AS
    SELECT c.consumer_number, c.consumer_id, c.name,
           CASE WHEN c.mobile IS NULL THEN NULL ELSE 'XXXXXX' || right(c.mobile, 4) END
               AS mobile_masked,
           c.category_code, t.name AS category_name, c.load_kw, c.connected_on,
           c.division_code, c.subdivision_code, c.section_code, c.feeder_code, c.dtr_code,
           c.route_code, c.language, c.status, m.meter_serial, m.meter_type
    FROM billing.consumers c
    JOIN billing.tariff_categories t ON t.code = c.category_code
    LEFT JOIN billing.meters m ON m.consumer_number = c.consumer_number""",
    "CREATE VIEW api.meters AS SELECT * FROM billing.meters",
    """CREATE VIEW api.bills AS
    SELECT b.consumer_number, b.consumption_month,
           date_trunc('month', b.bill_date AT TIME ZONE 'Asia/Kolkata')::date AS bill_month,
           b.bill_number, b.bill_date, b.due_date, b.tariff_code, b.basis, b.reading_status,
           b.prev_reading, b.curr_reading, b.billed_kwh, b.energy_paise, b.fixed_paise,
           b.duty_paise, b.meter_rent_paise,
           b.energy_paise + b.fixed_paise + b.duty_paise + b.meter_rent_paise AS current_paise,
           b.arrears_paise, b.dps_paise, b.rebate_paise, b.payable_paise,
           round((b.energy_paise + b.fixed_paise + b.duty_paise + b.meter_rent_paise) / 100.0, 2)
               AS current_rupees,
           round(b.arrears_paise / 100.0, 2) AS arrears_rupees,
           round(b.payable_paise / 100.0, 2) AS payable_rupees
    FROM billing.bills b""",
    """CREATE VIEW api.payments AS
    SELECT p.receipt_number, p.consumer_number, c.division_code, p.consumption_month,
           p.bill_number, p.paid_at, p.amount_paise, round(p.amount_paise / 100.0, 2)
               AS amount_rupees, p.mode
    FROM billing.payments p JOIN billing.consumers c ON c.consumer_number = p.consumer_number""",
    """CREATE VIEW api.security_deposits AS
    SELECT d.*, round(d.amount_paise / 100.0, 2) AS amount_rupees
    FROM billing.security_deposits d""",
    """CREATE VIEW api.new_connection_applications AS WITH asof AS (
    SELECT value::timestamptz AS t, (value::timestamptz AT TIME ZONE 'Asia/Kolkata')::date AS d
    FROM synth.meta WHERE key = 'loaded_until')
    SELECT a.application_number, a.applicant_name, a.category_code, a.load_kw, a.section_code,
           a.division_code, a.applied_at, a.needs_extension, a.estimate_issued_on,
           a.estimate_paid_on, a.due_by, a.released_on, a.consumer_number, a.status,
           CASE WHEN a.due_by IS NULL THEN NULL
                WHEN a.released_on IS NOT NULL THEN a.released_on > a.due_by
                ELSE asof.d > a.due_by END AS timeline_breached
    FROM billing.new_connection_applications a CROSS JOIN asof""",
    """CREATE VIEW api.disconnection_notices AS
    SELECT n.*, round(n.amount_due_paise / 100.0, 2) AS amount_due_rupees
    FROM billing.disconnection_notices n""",
    """CREATE VIEW api.vigilance_cases AS
    SELECT v.*, round(v.assessment_paise / 100.0, 2) AS assessment_rupees
    FROM billing.vigilance_cases v""",
    # arrears ageing for EX-31
    """CREATE VIEW api.arrears_ageing AS WITH asof AS (
    SELECT value::timestamptz AS t, (value::timestamptz AT TIME ZONE 'Asia/Kolkata')::date AS d
    FROM synth.meta WHERE key = 'loaded_until'),
    last_bill AS (
        SELECT DISTINCT ON (consumer_number) consumer_number, bill_date, payable_paise
        FROM billing.bills ORDER BY consumer_number, bill_date DESC),
    paid AS (
        SELECT p.consumer_number, sum(p.amount_paise) AS paid
        FROM billing.payments p JOIN last_bill l ON l.consumer_number = p.consumer_number
        WHERE p.paid_at >= l.bill_date GROUP BY p.consumer_number),
    outstanding AS (
        SELECT l.consumer_number, l.payable_paise - coalesce(paid.paid, 0) AS outstanding
        FROM last_bill l LEFT JOIN paid ON paid.consumer_number = l.consumer_number),
    portions AS (
        SELECT o.consumer_number, o.outstanding, b.bill_date,
               b.payable_paise - b.arrears_paise AS demand,
               coalesce(sum(b.payable_paise - b.arrears_paise) OVER (
                   PARTITION BY b.consumer_number ORDER BY b.bill_date DESC
                   ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS newer
        FROM outstanding o JOIN billing.bills b ON b.consumer_number = o.consumer_number
        WHERE o.outstanding > 0),
    aged AS (
        SELECT consumer_number, outstanding,
               greatest(0, least(demand, outstanding - newer)) AS amount,
               asof.d - (bill_date AT TIME ZONE 'Asia/Kolkata')::date AS age_days
        FROM portions CROSS JOIN asof),
    buckets AS (
        SELECT consumer_number, outstanding,
               sum(amount) FILTER (WHERE age_days <= 30) AS d0_30,
               sum(amount) FILTER (WHERE age_days BETWEEN 31 AND 60) AS d31_60,
               sum(amount) FILTER (WHERE age_days BETWEEN 61 AND 90) AS d61_90,
               sum(amount) FILTER (WHERE age_days > 90) AS d90,
               sum(amount) AS allocated
        FROM aged GROUP BY consumer_number, outstanding)
    SELECT b.consumer_number, c.division_code, c.section_code, c.category_code,
           b.outstanding AS outstanding_paise,
           coalesce(b.d0_30, 0) AS days_0_30_paise,
           coalesce(b.d31_60, 0) AS days_31_60_paise,
           coalesce(b.d61_90, 0) AS days_61_90_paise,
           coalesce(b.d90, 0) + (b.outstanding - b.allocated) AS days_90_plus_paise,
           round(b.outstanding / 100.0, 2) AS outstanding_rupees,
           (SELECT t FROM asof) AS as_of
    FROM buckets b JOIN billing.consumers c ON c.consumer_number = b.consumer_number""",
    """CREATE VIEW api.arrears_ageing_by_division AS
    SELECT division_code, count(*) AS accounts,
           sum(outstanding_paise) AS outstanding_paise,
           sum(days_0_30_paise) AS days_0_30_paise, sum(days_31_60_paise) AS days_31_60_paise,
           sum(days_61_90_paise) AS days_61_90_paise,
           sum(days_90_plus_paise) AS days_90_plus_paise, max(as_of) AS as_of
    FROM api.arrears_ageing GROUP BY division_code""",
    # collections for EX-17
    """CREATE VIEW api.collections_by_division_month AS
    WITH billed AS (
        SELECT c.division_code,
               date_trunc('month', b.bill_date AT TIME ZONE 'Asia/Kolkata')::date AS month,
               count(*) AS bills, sum(b.payable_paise - b.arrears_paise) AS billed_paise
        FROM billing.bills b JOIN billing.consumers c ON c.consumer_number = b.consumer_number
        GROUP BY 1, 2),
    collected AS (
        SELECT c.division_code,
               date_trunc('month', p.paid_at AT TIME ZONE 'Asia/Kolkata')::date AS month,
               count(*) AS payments, sum(p.amount_paise) AS collected_paise
        FROM billing.payments p
        JOIN billing.consumers c ON c.consumer_number = p.consumer_number
        GROUP BY 1, 2)
    SELECT division_code, month, coalesce(bills, 0) AS bills,
           coalesce(billed_paise, 0) AS billed_paise,
           round(coalesce(billed_paise, 0) / 100.0, 2) AS billed_rupees,
           coalesce(payments, 0) AS payments, coalesce(collected_paise, 0) AS collected_paise,
           round(coalesce(collected_paise, 0) / 100.0, 2) AS collected_rupees,
           round(coalesce(collected_paise, 0)::numeric / nullif(billed_paise, 0), 4)
               AS collection_efficiency
    FROM billed FULL JOIN collected USING (division_code, month)""",
    # zero consumption for EX-30
    """CREATE VIEW api.zero_consumption_accounts AS
    WITH ranked AS (
        SELECT consumer_number, consumption_month, billed_kwh,
               row_number() OVER (PARTITION BY consumer_number ORDER BY consumption_month DESC)
                   AS rn
        FROM billing.bills),
    runs AS (
        SELECT consumer_number, max(consumption_month) AS latest_month,
               coalesce(min(rn) FILTER (WHERE billed_kwh > 0) - 1, count(*)) AS zero_months
        FROM ranked GROUP BY consumer_number)
    SELECT r.consumer_number, c.name, c.division_code, c.section_code, c.category_code,
           r.latest_month, r.zero_months,
           (r.latest_month - make_interval(months => (r.zero_months - 1)::int))::date
               AS zero_since
    FROM runs r JOIN billing.consumers c ON c.consumer_number = r.consumer_number
    WHERE r.zero_months >= 1""",
    # service desk
    "CREATE VIEW api.tickets AS SELECT * FROM itsm.incidents",
    "CREATE VIEW api.ticket_work_notes AS SELECT * FROM itsm.work_notes",
    # procurement for EX-09/14/34
    "CREATE VIEW api.vendors AS SELECT * FROM procurement.vendors",
    "CREATE VIEW api.tenders AS SELECT * FROM procurement.tenders",
    """CREATE VIEW api.bids AS
    SELECT b.tender_number, b.vendor_code, v.name AS vendor_name, b.price_per_unit_paise,
           round(b.price_per_unit_paise / 100.0, 2) AS price_per_unit_rupees,
           b.price_per_unit_paise * t.quantity AS total_paise, b.warranty_months,
           b.delivery_weeks, b.ocr_accuracy_claim_pct, b.technical_score, b.remarks,
           rank() OVER (PARTITION BY b.tender_number ORDER BY b.price_per_unit_paise)
               AS price_rank,
           b.vendor_code = t.awarded_vendor_code AS awarded
    FROM procurement.bids b
    JOIN procurement.vendors v ON v.vendor_code = b.vendor_code
    JOIN procurement.tenders t ON t.tender_number = b.tender_number""",
    """CREATE VIEW api.po_deliveries AS
    WITH d AS (
        SELECT d.*, (d.delivered_at AT TIME ZONE 'Asia/Kolkata')::date AS delivered_on,
               po.delivery_due, po.unit_price_paise, po.ld_pct_per_week, po.ld_max_pct
        FROM procurement.po_deliveries d
        JOIN procurement.purchase_orders po ON po.po_number = d.po_number),
    w AS (
        SELECT d.*, ceil(greatest(0, d.delivered_on - d.delivery_due) / 7.0)::int AS weeks_late
        FROM d)
    SELECT po_number, batch_no, delivered_at, delivered_on, quantity, grn_number, delivery_due,
           weeks_late, least(weeks_late * ld_pct_per_week, ld_max_pct) AS ld_pct,
           round(quantity * unit_price_paise * least(weeks_late * ld_pct_per_week, ld_max_pct)
                 / 100) AS ld_paise
    FROM w""",
    """CREATE VIEW api.purchase_orders AS WITH asof AS (
    SELECT value::timestamptz AS t, (value::timestamptz AT TIME ZONE 'Asia/Kolkata')::date AS d
    FROM synth.meta WHERE key = 'loaded_until'),
    delivered AS (
        SELECT po_number, sum(quantity) AS delivered_qty,
               sum(quantity) FILTER (WHERE weeks_late = 0) AS on_time_qty,
               sum(ld_paise) AS ld_delivered_paise
        FROM api.po_deliveries GROUP BY po_number),
    p AS (
        SELECT po.*, coalesce(d.delivered_qty, 0) AS delivered_qty,
               coalesce(d.on_time_qty, 0) AS on_time_qty,
               coalesce(d.ld_delivered_paise, 0) AS ld_delivered_paise,
               po.quantity - coalesce(d.delivered_qty, 0) AS pending_qty,
               ceil(greatest(0, asof.d - po.delivery_due) / 7.0)::int AS weeks_late_as_of,
               asof.t AS as_of
        FROM procurement.purchase_orders po
        LEFT JOIN delivered d ON d.po_number = po.po_number CROSS JOIN asof)
    SELECT po_number, tender_number, vendor_code, po_date, item, quantity, unit_price_paise,
           quantity * unit_price_paise AS order_value_paise, delivery_due, ld_pct_per_week,
           ld_max_pct, delivered_qty, on_time_qty, pending_qty, weeks_late_as_of,
           ld_delivered_paise,
           CASE WHEN pending_qty > 0 THEN round(pending_qty * unit_price_paise
                * least(weeks_late_as_of * ld_pct_per_week, ld_max_pct) / 100) ELSE 0 END
               AS ld_pending_paise,
           as_of
    FROM p""",
    "CREATE VIEW api.sla_contracts AS SELECT * FROM procurement.sla_contracts",
    """CREATE VIEW api.sla_performance AS
    SELECT p.*, round(p.penalty_paise / 100.0, 2) AS penalty_rupees,
           p.uptime_pct >= c.uptime_target_pct AS uptime_met
    FROM procurement.sla_performance p
    JOIN procurement.sla_contracts c ON c.contract_number = p.contract_number""",
    """CREATE VIEW api.sla_penalty_by_quarter AS
    SELECT p.contract_number, date_trunc('quarter', p.month)::date AS quarter_start,
           count(*) AS months_reported, sum(p.hours_beyond) AS hours_beyond,
           sum(p.breaches_urban + p.breaches_rural) AS breaches,
           sum(p.hours_beyond) * c.penalty_pct_per_hour AS penalty_pct_uncapped,
           least(sum(p.hours_beyond) * c.penalty_pct_per_hour, c.penalty_max_pct) AS penalty_pct,
           round(c.quarterly_fee_paise
                 * least(sum(p.hours_beyond) * c.penalty_pct_per_hour, c.penalty_max_pct) / 100)
               AS penalty_paise
    FROM procurement.sla_performance p
    JOIN procurement.sla_contracts c ON c.contract_number = p.contract_number
    GROUP BY p.contract_number, date_trunc('quarter', p.month), c.penalty_pct_per_hour,
             c.penalty_max_pct, c.quarterly_fee_paise""",
)


def complaints_view() -> sql.Composed:
    """Complaint text with Aadhaar and phone numbers masked inside it (EX-19)."""
    return sql.SQL(
        """CREATE VIEW api.complaints AS
    SELECT complaint_number, consumer_number, application_number, complaint_type, channel,
           language,
           regexp_replace(regexp_replace(description, {}, {}, 'g'), {}, {}, 'g') AS description,
           division_code, section_code, status, registered_at, assigned_to, assigned_at,
           in_progress_at, resolved_at, closed_at,
           round(extract(epoch FROM resolved_at - registered_at) / 3600, 1) AS resolution_hours
    FROM crm.complaints"""
    ).format(
        sql.Literal(rules.AADHAAR_PATTERN),
        sql.Literal(rules.AADHAAR_REPLACEMENT),
        sql.Literal(rules.PHONE_PATTERN),
        sql.Literal(rules.PHONE_REPLACEMENT),
    )
