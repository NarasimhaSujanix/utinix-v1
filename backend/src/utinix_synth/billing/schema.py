"""Tables, keys, foreign keys and indexes of the billing replica.

Modelled on SAP IS-U (business partner, contract account, device, billing document, payment
document) with readable names. Tables are created without keys, bulk-loaded, then keyed and
indexed. Money is paise (bigint); the ``api`` views add rupee columns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import LiteralString

from psycopg import sql

Col = tuple[LiteralString, LiteralString]

SCHEMAS: tuple[LiteralString, ...] = ("network", "billing", "crm", "itsm", "procurement", "api")


@dataclass(frozen=True, slots=True)
class Table:
    name: LiteralString  # schema.table
    cols: tuple[Col, ...]
    key: tuple[LiteralString, ...]
    mutable: bool = False  # rows change state over time (upserted by the live feed)

    @property
    def columns(self) -> tuple[str, ...]:
        return tuple(c for c, _ in self.cols)

    @property
    def ident(self) -> sql.Identifier:
        return ident(self.name)

    def create(self) -> sql.Composed:
        return sql.SQL("CREATE TABLE {} ({})").format(
            self.ident,
            sql.SQL(", ").join(
                sql.SQL("{} {}").format(sql.Identifier(c), sql.SQL(t)) for c, t in self.cols
            ),
        )

    def add_key(self) -> sql.Composed:
        return sql.SQL("ALTER TABLE {} ADD PRIMARY KEY ({})").format(
            self.ident, sql.SQL(", ").join(sql.Identifier(k) for k in self.key)
        )


def ident(name: str) -> sql.Identifier:
    schema, _, table = name.partition(".")
    return sql.Identifier(schema, table)


_T: LiteralString = "text NOT NULL"
_TN: LiteralString = "text"
_I: LiteralString = "integer NOT NULL"
_B: LiteralString = "bigint NOT NULL"
_D: LiteralString = "date NOT NULL"
_DN: LiteralString = "date"
_TS: LiteralString = "timestamptz NOT NULL"
_TSN: LiteralString = "timestamptz"
_N: LiteralString = "numeric NOT NULL"

CIRCLE = Table("network.circle", (("code", _T), ("name", _T)), ("code",))
DIVISIONS = Table(
    "network.divisions",
    (("code", _T), ("circle_code", _T), ("name", _T), ("town", _T), ("pin", _I),
     ("languages", _T)),
    ("code",),
)  # fmt: skip
SUBDIVISIONS = Table(
    "network.subdivisions", (("code", _T), ("division_code", _T), ("name", _T)), ("code",)
)
SECTIONS = Table(
    "network.sections",
    (("code", _T), ("subdivision_code", _T), ("division_code", _T), ("name", _T), ("pin", _I)),
    ("code",),
)
FEEDERS = Table(
    "network.feeders",
    (("code", _T), ("section_code", _T), ("division_code", _T), ("name", _T), ("kind", _T),
     ("voltage_kv", _N), ("technical_loss", _N)),
    ("code",),
)  # fmt: skip
DTRS = Table("network.dtrs", (("code", _T), ("feeder_code", _T), ("kva", _I)), ("code",))
FEEDER_ENERGY = Table(
    "network.feeder_energy",
    (("feeder_code", _T), ("month", _D), ("input_kwh", _B), ("billed_kwh", _B),
     ("billed_amount_paise", _B), ("collected_amount_paise", _B), ("closed_at", _TS)),
    ("feeder_code", "month"),
)  # fmt: skip

TARIFF_CATEGORIES = Table("billing.tariff_categories", (("code", _T), ("name", _T)), ("code",))
TARIFF_ORDERS = Table(
    "billing.tariff_orders",
    (("code", _T), ("title", _T), ("effective_from", _D), ("due_days", _I),
     ("prompt_rebate_pct", _N), ("dps_pct_per_month", _N)),
    ("code",),
)  # fmt: skip
TARIFF_RATES = Table(
    "billing.tariff_rates",
    (("order_code", _T), ("category_code", _T), ("fixed_paise_per_kw", _I), ("duty_pct", _I),
     ("kj_monthly_paise", _I)),
    ("order_code", "category_code"),
)  # fmt: skip
TARIFF_SLABS = Table(
    "billing.tariff_slabs",
    (("order_code", _T), ("category_code", _T), ("slab_no", _I), ("from_kwh", _I),
     ("up_to_kwh", "integer"), ("paise_per_kwh", _I)),
    ("order_code", "category_code", "slab_no"),
)  # fmt: skip
METER_RENTS = Table(
    "billing.meter_rents",
    (("order_code", _T), ("meter_type", _T), ("paise_per_month", _I)),
    ("order_code", "meter_type"),
)
CONSUMERS = Table(
    "billing.consumers",
    (("consumer_number", _T), ("consumer_id", "uuid NOT NULL"), ("name", _T), ("address", _T),
     ("mobile", _TN), ("email", _TN), ("aadhaar_ref", _T), ("category_code", _T),
     ("load_kw", _N), ("connected_on", _D), ("division_code", _T), ("subdivision_code", _T),
     ("section_code", _T), ("feeder_code", _T), ("dtr_code", _T), ("route_code", _TN),
     ("language", _T), ("status", _T), ("live_from", _TS)),
    ("consumer_number",),
)  # fmt: skip
METERS = Table(
    "billing.meters",
    (("meter_serial", _T), ("consumer_number", _T), ("meter_type", _T), ("make", _T),
     ("phase", _I), ("installed_on", _D)),
    ("meter_serial",),
)  # fmt: skip
BILLS = Table(
    "billing.bills",
    (("consumer_number", _T), ("consumption_month", _D), ("bill_number", _T),
     ("bill_date", _TS), ("due_date", _D), ("tariff_code", _T), ("basis", _T),
     ("reading_status", _T), ("prev_reading", "bigint"), ("curr_reading", "bigint"),
     ("billed_kwh", _B), ("energy_paise", _B), ("fixed_paise", _B), ("duty_paise", _B),
     ("meter_rent_paise", _B), ("arrears_paise", _B), ("dps_paise", _B),
     ("rebate_paise", _B), ("payable_paise", _B)),
    ("consumer_number", "consumption_month"),
)  # fmt: skip
PAYMENTS = Table(
    "billing.payments",
    (("receipt_number", _T), ("consumer_number", _T), ("consumption_month", _D),
     ("bill_number", _T), ("paid_at", _TS), ("amount_paise", _B), ("mode", _T)),
    ("receipt_number",),
)  # fmt: skip
SECURITY_DEPOSITS = Table(
    "billing.security_deposits",
    (("deposit_number", _T), ("consumer_number", _T), ("deposited_on", _D),
     ("expected_monthly_bill_paise", _B), ("basis_months", _I), ("amount_paise", _B)),
    ("deposit_number",),
)  # fmt: skip
APPLICATIONS = Table(
    "billing.new_connection_applications",
    (("application_number", _T), ("applicant_name", _T), ("category_code", _T),
     ("load_kw", _N), ("section_code", _T), ("division_code", _T), ("applied_at", _TS),
     ("needs_extension", "boolean NOT NULL"), ("estimate_issued_on", _DN),
     ("estimate_paid_on", _DN), ("due_by", _DN), ("released_on", _DN),
     ("consumer_number", _TN), ("status", _T)),
    ("application_number",),
    mutable=True,
)  # fmt: skip
NOTICES = Table(
    "billing.disconnection_notices",
    (("notice_number", _T), ("consumer_number", _T), ("consumption_month", _D),
     ("bill_number", _T), ("issued_at", _TS), ("amount_due_paise", _B),
     ("avg_current_paise", _B), ("expires_on", _D), ("status", _T), ("settled_at", _TSN)),
    ("notice_number",),
    mutable=True,
)  # fmt: skip
VIGILANCE = Table(
    "billing.vigilance_cases",
    (("case_number", _T), ("consumer_number", _T), ("division_code", _T),
     ("inspected_at", _TS), ("tamper_from_month", _D), ("tamper_months", _I),
     ("unrecorded_kwh", _B), ("assessed_energy_charge_paise", _B),
     ("assessment_paise", "bigint"), ("provisional_served_on", _DN),
     ("objection_deadline", _DN), ("objection_filed_on", _DN), ("final_order_on", _DN),
     ("status", _T)),
    ("case_number",),
    mutable=True,
)  # fmt: skip

COMPLAINTS = Table(
    "crm.complaints",
    (("complaint_number", _T), ("consumer_number", _TN), ("application_number", _TN),
     ("complaint_type", _T), ("channel", _T), ("language", _T), ("description", _T),
     ("division_code", _T), ("section_code", _T), ("status", _T), ("registered_at", _TS),
     ("assigned_to", _TN), ("assigned_at", _TSN), ("in_progress_at", _TSN),
     ("resolved_at", _TSN), ("closed_at", _TSN)),
    ("complaint_number",),
    mutable=True,
)  # fmt: skip

INCIDENTS = Table(
    "itsm.incidents",
    (("ticket_number", _T), ("title", _T), ("description", _T), ("category", _T),
     ("priority", _T), ("raised_by", _T), ("raised_from_office", _T), ("assignee", _TN),
     ("status", _T), ("created_at", _TS), ("assigned_at", _TSN), ("in_progress_at", _TSN),
     ("awaiting_approval_at", _TSN), ("approval_requested_from", _TN), ("approved_at", _TSN),
     ("resolved_at", _TSN), ("closed_at", _TSN), ("resolution", _TN)),
    ("ticket_number",),
    mutable=True,
)  # fmt: skip
WORK_NOTES = Table(
    "itsm.work_notes",
    (("ticket_number", _T), ("note_seq", _I), ("noted_at", _TS), ("author", _T),
     ("note", _T)),
    ("ticket_number", "note_seq"),
)  # fmt: skip

VENDORS = Table(
    "procurement.vendors",
    (("vendor_code", _T), ("name", _T), ("city", _T), ("supplies", _T)),
    ("vendor_code",),
)
TENDERS = Table(
    "procurement.tenders",
    (("tender_number", _T), ("title", _T), ("published_on", _D), ("opened_on", _D),
     ("quantity", _I), ("status", _T), ("awarded_vendor_code", _TN)),
    ("tender_number",),
)  # fmt: skip
BIDS = Table(
    "procurement.bids",
    (("tender_number", _T), ("vendor_code", _T), ("price_per_unit_paise", _B),
     ("warranty_months", _I), ("delivery_weeks", _I), ("ocr_accuracy_claim_pct", _N),
     ("technical_score", _I), ("remarks", _T)),
    ("tender_number", "vendor_code"),
)  # fmt: skip
PURCHASE_ORDERS = Table(
    "procurement.purchase_orders",
    (("po_number", _T), ("tender_number", _T), ("vendor_code", _T), ("po_date", _D),
     ("item", _T), ("quantity", _I), ("unit_price_paise", _B), ("delivery_due", _D),
     ("ld_pct_per_week", _N), ("ld_max_pct", _N)),
    ("po_number",),
)  # fmt: skip
PO_DELIVERIES = Table(
    "procurement.po_deliveries",
    (("po_number", _T), ("batch_no", _I), ("delivered_at", _TS), ("quantity", _I),
     ("grn_number", _T)),
    ("po_number", "batch_no"),
)  # fmt: skip
SLA_CONTRACTS = Table(
    "procurement.sla_contracts",
    (("contract_number", _T), ("vendor_code", _T), ("scope", _T), ("start_on", _D),
     ("end_on", _D), ("uptime_target_pct", _N), ("response_hours_urban", _I),
     ("response_hours_rural", _I), ("penalty_pct_per_hour", _N), ("penalty_max_pct", _N),
     ("quarterly_fee_paise", _B)),
    ("contract_number",),
)  # fmt: skip
SLA_PERFORMANCE = Table(
    "procurement.sla_performance",
    (("contract_number", _T), ("month", _D), ("reported_at", _TS), ("uptime_pct", _N),
     ("calls_urban", _I), ("calls_rural", _I), ("avg_response_hours_urban", _N),
     ("avg_response_hours_rural", _N), ("breaches_urban", _I), ("breaches_rural", _I),
     ("hours_beyond", _N), ("penalty_paise", _B)),
    ("contract_number", "month"),
)  # fmt: skip

TABLES: tuple[Table, ...] = (
    CIRCLE, DIVISIONS, SUBDIVISIONS, SECTIONS, FEEDERS, DTRS, FEEDER_ENERGY,
    TARIFF_CATEGORIES, TARIFF_ORDERS, TARIFF_RATES, TARIFF_SLABS, METER_RENTS,
    CONSUMERS, METERS, BILLS, PAYMENTS, SECURITY_DEPOSITS, APPLICATIONS, NOTICES, VIGILANCE,
    COMPLAINTS, INCIDENTS, WORK_NOTES,
    VENDORS, TENDERS, BIDS, PURCHASE_ORDERS, PO_DELIVERIES, SLA_CONTRACTS, SLA_PERFORMANCE,
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class ForeignKey:
    table: Table
    cols: tuple[str, ...]
    ref: Table
    ref_cols: tuple[str, ...]

    def add(self) -> sql.Composed:
        return sql.SQL("ALTER TABLE {} ADD FOREIGN KEY ({}) REFERENCES {} ({})").format(
            self.table.ident,
            sql.SQL(", ").join(sql.Identifier(c) for c in self.cols),
            self.ref.ident,
            sql.SQL(", ").join(sql.Identifier(c) for c in self.ref_cols),
        )

    def orphans(self) -> sql.Composed:
        """Rows whose (non-null) reference has no target."""
        match = sql.SQL(" AND ").join(
            sql.SQL("r.{} = t.{}").format(sql.Identifier(rc), sql.Identifier(c))
            for c, rc in zip(self.cols, self.ref_cols, strict=True)
        )
        present = sql.SQL(" AND ").join(
            sql.SQL("t.{} IS NOT NULL").format(sql.Identifier(c)) for c in self.cols
        )
        return sql.SQL(
            "SELECT count(*) FROM {} t WHERE {} AND NOT EXISTS (SELECT 1 FROM {} r WHERE {})"
        ).format(self.table.ident, present, self.ref.ident, match)

    @property
    def label(self) -> str:
        return f"{self.table.name}({', '.join(self.cols)}) -> {self.ref.name}"


def _fk(table: Table, cols: str, ref: Table, ref_cols: str | None = None) -> ForeignKey:
    c = tuple(cols.split(","))
    return ForeignKey(table, c, ref, tuple(ref_cols.split(",")) if ref_cols else ref.key)


FOREIGN_KEYS: tuple[ForeignKey, ...] = (
    _fk(DIVISIONS, "circle_code", CIRCLE),
    _fk(SUBDIVISIONS, "division_code", DIVISIONS),
    _fk(SECTIONS, "subdivision_code", SUBDIVISIONS),
    _fk(SECTIONS, "division_code", DIVISIONS),
    _fk(FEEDERS, "section_code", SECTIONS),
    _fk(FEEDERS, "division_code", DIVISIONS),
    _fk(DTRS, "feeder_code", FEEDERS),
    _fk(FEEDER_ENERGY, "feeder_code", FEEDERS),
    _fk(TARIFF_RATES, "order_code", TARIFF_ORDERS),
    _fk(TARIFF_RATES, "category_code", TARIFF_CATEGORIES),
    _fk(TARIFF_SLABS, "order_code,category_code", TARIFF_RATES),
    _fk(METER_RENTS, "order_code", TARIFF_ORDERS),
    _fk(CONSUMERS, "category_code", TARIFF_CATEGORIES),
    _fk(CONSUMERS, "division_code", DIVISIONS),
    _fk(CONSUMERS, "subdivision_code", SUBDIVISIONS),
    _fk(CONSUMERS, "section_code", SECTIONS),
    _fk(CONSUMERS, "feeder_code", FEEDERS),
    _fk(CONSUMERS, "dtr_code", DTRS),
    _fk(METERS, "consumer_number", CONSUMERS),
    _fk(BILLS, "consumer_number", CONSUMERS),
    _fk(BILLS, "tariff_code", TARIFF_ORDERS),
    _fk(PAYMENTS, "consumer_number,consumption_month", BILLS),
    _fk(SECURITY_DEPOSITS, "consumer_number", CONSUMERS),
    _fk(APPLICATIONS, "consumer_number", CONSUMERS),
    _fk(APPLICATIONS, "section_code", SECTIONS),
    _fk(APPLICATIONS, "category_code", TARIFF_CATEGORIES),
    _fk(NOTICES, "consumer_number,consumption_month", BILLS),
    _fk(VIGILANCE, "consumer_number", CONSUMERS),
    _fk(COMPLAINTS, "consumer_number", CONSUMERS),
    _fk(COMPLAINTS, "application_number", APPLICATIONS),
    _fk(COMPLAINTS, "section_code", SECTIONS),
    _fk(WORK_NOTES, "ticket_number", INCIDENTS),
    _fk(TENDERS, "awarded_vendor_code", VENDORS),
    _fk(BIDS, "tender_number", TENDERS),
    _fk(BIDS, "vendor_code", VENDORS),
    _fk(PURCHASE_ORDERS, "tender_number", TENDERS),
    _fk(PURCHASE_ORDERS, "vendor_code", VENDORS),
    _fk(PO_DELIVERIES, "po_number", PURCHASE_ORDERS),
    _fk(SLA_CONTRACTS, "vendor_code", VENDORS),
    _fk(SLA_PERFORMANCE, "contract_number", SLA_CONTRACTS),
)

INDEXES: tuple[LiteralString, ...] = (
    "CREATE UNIQUE INDEX ON billing.bills (bill_number)",
    "CREATE INDEX ON billing.bills (bill_date)",
    "CREATE INDEX ON billing.payments (consumer_number, paid_at)",
    "CREATE INDEX ON billing.payments (paid_at)",
    "CREATE INDEX ON billing.consumers (division_code, section_code)",
    "CREATE INDEX ON billing.consumers (feeder_code)",
    "CREATE UNIQUE INDEX ON billing.meters (consumer_number)",
    "CREATE INDEX ON billing.disconnection_notices (consumer_number)",
    "CREATE INDEX ON crm.complaints (registered_at)",
    "CREATE INDEX ON crm.complaints (consumer_number)",
    "CREATE INDEX ON itsm.incidents (created_at)",
    "CREATE INDEX ON network.feeder_energy (month)",
)
