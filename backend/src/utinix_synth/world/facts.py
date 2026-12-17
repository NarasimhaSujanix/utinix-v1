"""Named facts that more than one writer must agree on, and that the documents state.

If a document says it, a database holds it, or an answer key checks it, the value lives here.
Rules on bills (due days, DPS, rebate, rates) live in ``tariff.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

# HR leave rules, shared by HRMS and the leave documents


@dataclass(frozen=True, slots=True)
class LeaveType:
    code: str
    name: str
    days_per_year: int  # 0: granted per event (maternity, paternity)
    max_accumulation: int | None
    regular: bool  # available to regular staff
    contract: bool  # available to contract staff
    per_event_days: int = 0
    note: str = ""


LEAVE_TYPES: tuple[LeaveType, ...] = (
    LeaveType("EL", "Earned Leave", 30, 300, regular=True, contract=False,
              note="Accrues at 2.5 days a month; up to 300 days may be accumulated."),
    LeaveType("CL", "Casual Leave", 12, None, regular=True, contract=True,
              note="Lapses on 31 December; not more than 5 days at a time."),
    LeaveType("HPL", "Half Pay Leave", 20, 480, regular=True, contract=False,
              note="Commuted on medical certificate at two half-pay days per full day."),
    LeaveType("SL", "Sick Leave (contract staff)", 10, 30, regular=False, contract=True,
              note="On medical certificate beyond 2 days."),
    LeaveType("ML", "Maternity Leave", 0, None, regular=True, contract=True, per_event_days=182,
              note="26 weeks for the first two children, 12 weeks from the third. Contract staff "
                   "qualify after 80 days of work in the 12 months before the expected delivery."),
    LeaveType("PTL", "Paternity Leave", 0, None, regular=True, contract=True, per_event_days=15,
              note="Within 6 months of the birth."),
    LeaveType("CO", "Compensatory Off", 0, 10, regular=True, contract=True,
              note="For field staff who work on a holiday during restoration; use within 90 days."),
)  # fmt: skip

# Supply code rules, shared by billing and the supply code document

THEFT_ASSESSMENT_MULTIPLE = 3  # times the assessed energy charge for the tampering period
THEFT_ASSESSMENT_MAX_MONTHS = 12
THEFT_OBJECTION_DAYS = 7
NEW_CONNECTION_DAYS_NO_EXTENSION = 7  # LT, complete application, no network extension
NEW_CONNECTION_DAYS_WITH_EXTENSION = 30  # after payment of the estimate
SECURITY_DEPOSIT_MONTHS = 2  # of the average expected bill
DISCONNECTION_NOTICE_DAYS = 15
DISCONNECTION_ARREARS_MONTHS = 3  # arrears above three months of current charges

# Procurement: the handheld tender, its order and the support contract

TENDER_NO = "KPDL/PROC/2026/017"
TENDER_TITLE = "Supply of 400 spot-billing handheld devices with OCR camera"
TENDER_OPENED = date(2026, 6, 18)


@dataclass(frozen=True, slots=True)
class Bid:
    vendor: str
    price_per_unit_paise: int
    warranty_months: int
    delivery_weeks: int
    ocr_accuracy_claim_pct: float
    technical_score: int  # out of 100
    remarks: str


BIDS: tuple[Bid, ...] = (
    Bid("Kalinga Digital Devices Pvt Ltd", 2_485_000, 24, 10, 97.5, 78,
        "Lowest warranty; battery 6,000 mAh."),
    Bid("Mahanadi Systems Pvt Ltd", 2_640_000, 36, 12, 98.2, 86,
        "Highest technical score; local service centre in Cuttack."),
    Bid("Utkal Field Tech LLP", 2_590_000, 24, 8, 96.0, 71,
        "Fastest delivery; no prior discom supply."),
)  # fmt: skip
AWARDED_VENDOR = "Mahanadi Systems Pvt Ltd"
PO_NO = "KPDL/PO/2026/0412"
PO_DATE = date(2026, 8, 1)
PO_QUANTITY = 400
PO_DELIVERY_DUE = date(2026, 10, 31)
PO_DELIVERED_BY_NOW = 250  # planted: 150 handhelds late (EX-09)
PO_LD_PCT_PER_WEEK = 0.5  # liquidated damages on undelivered value, max 10%
PO_LD_MAX_PCT = 10

SLA_CONTRACT_NO = "KPDL/AMC/2026/006"
SLA_VENDOR = AWARDED_VENDOR
SLA_UPTIME_PCT = 98.0
SLA_RESPONSE_HOURS_URBAN = 4
SLA_RESPONSE_HOURS_RURAL = 24
SLA_PENALTY_PCT_PER_HOUR = 0.5  # of the quarterly fee, per hour beyond the response time
SLA_PENALTY_MAX_PCT = 15
SLA_QUARTERLY_FEE_PAISE = 1_850_000_00

# Service desk tickets named in the example cases

TICKET_EX12 = "INC-20412"  # "Spot-billing handheld not syncing readings", section D1S2E1
TICKET_EX38 = "INC-20977"  # "VPN not connecting on field tablet", needs approval to reset token

# TrueRead: OCR model versions and review rules

OCR_MODEL_BEFORE = "ocr-meter v3.1"
OCR_MODEL_AFTER = "ocr-meter v3.2"  # rolled out 1 July 2026; the July dip, fixed in v3.2.1
OCR_MODEL_FIX = "ocr-meter v3.2.1"
OCR_MODEL_FIX_DATE = date(2026, 8, 6)
OCR_REVIEW_BELOW_CONFIDENCE = 0.70
QC_SAMPLE_PCT = 5
