"""Pure rules the billing replica applies: masking, AT&C, liquidated damages, SLA penalties.

The SQL views apply the same rules; unit tests pin the Python versions, and ``answer_keys``
cross-checks them against the database.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta

from utinix_synth.world import facts, ids
from utinix_synth.world.config import IST
from utinix_synth.world.history import add_months

# Masking (I-6). The patterns use only syntax that Python ``re`` and Postgres ARE share, so the
# view and the tests apply the very same expression.
AADHAAR_PATTERN = r"(?<![0-9])[2-9][0-9]{3}[ -]?[0-9]{4}[ -]?([0-9]{4})(?![0-9])"
AADHAAR_REPLACEMENT = r"XXXX-XXXX-\1"
PHONE_PATTERN = r"(?<![0-9])(?:\+91[ -]?)?[6-9][0-9]{4}[ -]?[0-9]([0-9]{4})(?![0-9])"
PHONE_REPLACEMENT = r"XXXXXX\1"

# Leak scan: the synthetic patterns from world/ids.py (12-digit Aadhaar, 10-digit mobile), unmasked.
LEAK_AADHAAR = rf"(?<![0-9]){ids.AADHAAR_PREFIX}[ -]?[0-9]{{4}}[ -]?[0-9]{{4}}(?![0-9])"
LEAK_PHONE = rf"(?<![0-9]){ids.MOBILE_PREFIX} ?[0-9]{{5}}(?![0-9])"


def mask_text(text: str) -> str:
    """Free text as the ``api`` view shows it: Aadhaar first, then phone numbers."""
    return re.sub(
        PHONE_PATTERN, PHONE_REPLACEMENT, re.sub(AADHAAR_PATTERN, AADHAAR_REPLACEMENT, text)
    )


def mask_mobile(mobile: str | None) -> str | None:
    return None if mobile is None else "XXXXXX" + mobile[-4:]


def mask_aadhaar(number: str) -> str:
    return "XXXX-XXXX-" + number.replace(" ", "").replace("-", "")[-4:]


def has_leak(text: str) -> bool:
    return bool(re.search(LEAK_AADHAAR, text) or re.search(LEAK_PHONE, text))


# Energy accounting


def feeder_close(month: date) -> datetime:
    """When a consumption month's energy account closes: the 15th of the month after next.

    Every bill for the month is out by then (the latest reading lands about 40 days after the
    month ends), and so are the receipts of the billing cycle (the month after the consumption
    month), which are what the account counts as collected (cash basis).
    """
    return datetime.combine(add_months(month, 2).replace(day=15), time(6, 0), IST)


def input_kwh(true_kwh: int, technical_loss: float, theft_loss: float) -> int:
    return round(true_kwh / (1 - technical_loss - theft_loss))


def atc_loss(input_energy: int, billed_kwh: int, billed_amount: int, collected: int) -> float:
    """AT&C loss = 1 - (billed kWh / input kWh) x (collected / billed amount).

    The views take billed kWh and input kWh for the month, and collected and billed amount over
    the trailing twelve months, so one large account paying late does not swing a feeder.
    """
    if input_energy <= 0 or billed_amount <= 0:
        return 0.0
    return 1 - (billed_kwh / input_energy) * (collected / billed_amount)


# Procurement


def weeks_late(due: date, on: date) -> int:
    """Whole weeks of delay, a part week counting as a week."""
    return math.ceil(max(0, (on - due).days) / 7)


def ld_pct(due: date, on: date) -> float:
    return min(facts.PO_LD_PCT_PER_WEEK * weeks_late(due, on), float(facts.PO_LD_MAX_PCT))


def liquidated_damages(value_paise: int, due: date, on: date) -> int:
    """LD on a late (or still undelivered) value, at the PO rate per week, capped."""
    return round(value_paise * ld_pct(due, on) / 100)


def sla_penalty_pct(hours_beyond: float) -> float:
    """Penalty for one quarter, as a share of the quarterly fee, capped."""
    return min(facts.SLA_PENALTY_PCT_PER_HOUR * hours_beyond, float(facts.SLA_PENALTY_MAX_PCT))


def sla_penalty(hours_beyond: float) -> int:
    return round(facts.SLA_QUARTERLY_FEE_PAISE * sla_penalty_pct(hours_beyond) / 100)


def at(day: date, hour: int = 10, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), IST)


def end_of(day: date) -> datetime:
    """The first instant after ``day`` (IST)."""
    return datetime.combine(day + timedelta(days=1), time(0, 0), IST)
