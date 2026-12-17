"""Synthetic identifier patterns. Every value that looks personal comes from here.

The nightly leak scan (plan 03 section 4.6) searches for these patterns; the target is zero hits
outside the source databases. Patterns:

- Aadhaar: 12 digits starting ``9999``, with a valid Verhoeff check digit so Shield's detector
  treats it as an Aadhaar number. Billing never stores it; it appears only inside complaint text
  (EX-19) and HRMS.
- Mobile: ``99990`` followed by 5 digits: consumers 00001-98999, staff 99001-99999.
- Consumer number: ``5`` + division digit + 10 digits.
- Meter serial: ``KPM`` + 8 digits. Employee code: ``KP`` + 5 digits.
"""

from __future__ import annotations

# Verhoeff tables (dihedral group D5), as used by UIDAI for the Aadhaar check digit.
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5), (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7), (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3), (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)  # fmt: skip
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7), (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)  # fmt: skip
_INV = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)

AADHAAR_PREFIX = "9999"
MOBILE_PREFIX = "99990"


def verhoeff_digit(digits: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return str(_INV[c])


def verhoeff_ok(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def aadhaar(n: int) -> str:
    """The n-th synthetic Aadhaar number: ``9999`` + 7 digits + Verhoeff check digit."""
    body = f"{AADHAAR_PREFIX}{n % 10_000_000:07d}"
    return body + verhoeff_digit(body)


def mobile(n: int) -> str:
    return f"{MOBILE_PREFIX}{n % 100_000:05d}"


def consumer_number(division_digit: int, n: int) -> str:
    return f"5{division_digit}{n:010d}"


def meter_serial(n: int) -> str:
    return f"KPM{n:08d}"


def employee_code(n: int) -> str:
    return f"KP{n:05d}"
