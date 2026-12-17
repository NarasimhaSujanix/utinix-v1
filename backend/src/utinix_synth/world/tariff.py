"""Two synthetic retail tariff orders, Odisha-style categories. Money is in paise (int).

Order 2025 applies to bills for consumption months April 2025 to March 2026; order 2026 from
April 2026 (consumption before April 2025 also uses order 2025). The corpus's tariff order
documents are written from these tables, so an answer from a document matches the bills.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

CATEGORIES: dict[str, str] = {
    "KJ": "Kutir Jyoti (BPL household)",
    "DOM": "Domestic (LT-D)",
    "GP": "General Purpose (LT, below 110 kVA)",
    "IRR": "Irrigation Pumping and Agriculture",
    "LTI": "LT Industrial (S)",
    "PL": "Public Lighting",
    "SPP": "Specified Public Purpose",
    "HT": "HT Industrial (11 kV)",
}


@dataclass(frozen=True, slots=True)
class Slab:
    up_to_kwh: int | None  # None: no upper limit
    paise_per_kwh: int


@dataclass(frozen=True, slots=True)
class Rate:
    slabs: tuple[Slab, ...]
    fixed_paise_per_kw: int  # monthly fixed or demand charge per kW of sanctioned load
    duty_pct: int  # electricity duty on energy charge
    kj_monthly_paise: int = 0  # Kutir Jyoti flat charge for the first 30 units


@dataclass(frozen=True, slots=True)
class TariffOrder:
    code: str  # "TO-2025", "TO-2026"
    title: str
    effective_from: date
    rates: dict[str, Rate]
    meter_rent_paise: dict[str, int]  # by meter type
    due_days: int = 15
    prompt_rebate_pct: int = 1  # of energy charge, if paid by the due date; credited next bill
    dps_pct_per_month: float = 1.25  # delayed payment surcharge on unpaid arrears


def _s(*pairs: tuple[int | None, int]) -> tuple[Slab, ...]:
    return tuple(Slab(up, rate) for up, rate in pairs)


ORDER_2025 = TariffOrder(
    code="TO-2025",
    title="Retail Supply Tariff Order 2025-26 (synthetic)",
    effective_from=date(2025, 4, 1),
    rates={
        "KJ": Rate(_s((None, 300)), 0, 4, kj_monthly_paise=8000),
        "DOM": Rate(_s((50, 300), (200, 480), (400, 580), (None, 620)), 2000, 4),
        "GP": Rate(_s((100, 540), (None, 620)), 3000, 8),
        "IRR": Rate(_s((None, 150)), 2000, 0),
        "LTI": Rate(_s((None, 570)), 10000, 8),
        "PL": Rate(_s((None, 570)), 2000, 0),
        "SPP": Rate(_s((None, 570)), 5000, 4),
        "HT": Rate(_s((None, 520)), 25000, 8),
    },
    meter_rent_paise={"electromechanical": 1000, "static": 2000, "smart": 0},
)

ORDER_2026 = TariffOrder(
    code="TO-2026",
    title="Retail Supply Tariff Order 2026-27 (synthetic)",
    effective_from=date(2026, 4, 1),
    rates={
        "KJ": Rate(_s((None, 300)), 0, 4, kj_monthly_paise=9000),
        "DOM": Rate(_s((50, 300), (200, 490), (400, 590), (None, 640)), 2500, 4),
        "GP": Rate(_s((100, 560), (None, 640)), 3000, 8),
        "IRR": Rate(_s((None, 150)), 2000, 0),
        "LTI": Rate(_s((None, 590)), 10000, 8),
        "PL": Rate(_s((None, 580)), 2000, 0),
        "SPP": Rate(_s((None, 580)), 5000, 4),
        "HT": Rate(_s((None, 535)), 27500, 8),
    },
    meter_rent_paise={"electromechanical": 1000, "static": 2000, "smart": 0},
)

ORDERS = (ORDER_2025, ORDER_2026)


def order_for(consumption_month: date) -> TariffOrder:
    return ORDER_2026 if consumption_month >= ORDER_2026.effective_from else ORDER_2025


@dataclass(frozen=True, slots=True)
class Charges:
    energy: int
    fixed: int
    duty: int
    meter_rent: int

    @property
    def total(self) -> int:
        return self.energy + self.fixed + self.duty + self.meter_rent


def energy_charge(order: TariffOrder, category: str, kwh: int) -> int:
    rate = order.rates[category]
    if category == "KJ":  # flat for the first 30 units, then domestic slabs for the rest
        return rate.kj_monthly_paise + _slabbed(order.rates["DOM"].slabs, max(0, kwh - 30))
    return _slabbed(rate.slabs, kwh)


def _slabbed(slabs: tuple[Slab, ...], kwh: int) -> int:
    total, floor = 0, 0
    for slab in slabs:
        top = kwh if slab.up_to_kwh is None else min(kwh, slab.up_to_kwh)
        if top > floor:
            total += (top - floor) * slab.paise_per_kwh
        if slab.up_to_kwh is None or kwh <= slab.up_to_kwh:
            break
        floor = slab.up_to_kwh
    return total


def charges(order: TariffOrder, category: str, kwh: int, load_kw: float, meter: str) -> Charges:
    rate = order.rates[category]
    energy = energy_charge(order, category, kwh)
    fixed = round(max(1.0, load_kw) * rate.fixed_paise_per_kw)
    duty = round(energy * rate.duty_pct / 100)
    return Charges(energy, fixed, duty, order.meter_rent_paise[meter])
