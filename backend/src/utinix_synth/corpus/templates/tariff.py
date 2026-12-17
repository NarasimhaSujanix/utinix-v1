"""The two retail supply tariff orders, written from ``world/tariff.py`` so they cannot drift."""

from __future__ import annotations

from datetime import timedelta

from utinix_synth.corpus.model import ALL_STAFF, Document
from utinix_synth.corpus.templates.fmt import day, pct, rate, rs
from utinix_synth.world.config import ORG_NAME, ORG_SHORT
from utinix_synth.world.tariff import (
    CATEGORIES,
    ORDER_2025,
    ORDER_2026,
    Slab,
    TariffOrder,
    charges,
    energy_charge,
)

COLLECTION = "Commercial and Tariff"
TARIFF_KEY = "tariff-order"  # one document; each order is a version, in ORDERS order
TARIFF_TITLE = "Retail Supply Tariff Order (synthetic)"
CHARGING_ORDERS = (ORDER_2026,)  # orders that carry the charging-station clause (EX-07)
FIRST_SECTION = 4  # categories are sections 4..11, in CATEGORIES order
EXAMPLE_LOAD_KW = 6
EXAMPLE_UNITS = 250
EXAMPLE_METER = "static"
ILLUSTRATION_LOADS_KW = (1, 2, 3, 5, 6, 10)
METER_NAMES = {
    "electromechanical": "Electromechanical meter",
    "static": "Static (electronic) meter",
    "smart": "Smart meter",
}
_APPLIES: dict[str, str] = {
    "KJ": "Single-point household connections of consumers holding a valid BPL card under the "
    "State's Kutir Jyoti scheme, with a sanctioned load of not more than 1 kW.",
    "DOM": "Supply for residential use in houses and flats, including common lighting in "
    "residential complexes, hostels attached to educational institutions and places of worship "
    "in residential premises.",
    "GP": "Non-domestic LT supply for shops, offices, commercial establishments, hotels, "
    "hospitals, educational institutions and similar premises.",
    "IRR": "Supply for lift and pumping of water for irrigation and for agricultural purposes "
    "such as nurseries and horticulture, without any processing activity.",
    "LTI": "Supply for small industrial units on low tension, including workshops, flour mills, "
    "rice hullers, oil ghanis and cold storages.",
    "PL": "Supply to urban local bodies and panchayats for street lights and traffic signals.",
    "SPP": "Supply to government hospitals, public water works, sewerage pumping and public "
    "educational institutions notified as specified public purpose.",
    "HT": "Industrial supply at 11 kV. The charge per kW in this category is the demand "
    "charge on contract demand.",
}


def tariff_documents() -> list[Document]:
    """The orders as versions of one document, so only the order in force is retrieved."""
    return [_order(ORDER_2025, None, 1), _order(ORDER_2026, ORDER_2025, 2)]


def order_of_version(version: int) -> TariffOrder:
    return (ORDER_2025, ORDER_2026)[version - 1]


def fy(order: TariffOrder) -> str:
    year = order.effective_from.year
    return f"{year}-{(year + 1) % 100:02d}"


def kj_flat_units(order: TariffOrder) -> int:
    """Units covered by the Kutir Jyoti flat charge, read from ``energy_charge`` itself."""
    base = energy_charge(order, "KJ", 0)
    units = 0
    while energy_charge(order, "KJ", units + 1) == base:
        units += 1
        if units > 10_000:
            raise ValueError("Kutir Jyoti charge never rises")
    return units


def minimum_kw(order: TariffOrder) -> int:
    """The smallest load the fixed charge is levied on, read from ``charges`` itself."""
    dom = order.rates["DOM"]
    return round(charges(order, "DOM", 0, 0.0, "smart").fixed / dom.fixed_paise_per_kw)


def slab_label(slabs: tuple[Slab, ...], index: int) -> str:
    floor = 0 if index == 0 else slabs[index - 1].up_to_kwh or 0
    up = slabs[index].up_to_kwh
    if up is None:
        return "All units" if index == 0 else f"Above {floor} units"
    return f"First {up} units" if index == 0 else f"{floor + 1} to {up} units"


def _slab_table(slabs: tuple[Slab, ...]) -> str:
    rows = ["| Monthly consumption | Energy charge per unit (kWh) |", "|---|---|"]
    rows += [f"| {slab_label(slabs, i)} | {rate(s.paise_per_kwh)} |" for i, s in enumerate(slabs)]
    return "\n".join(rows)


def _category(order: TariffOrder, n: int, code: str) -> str:
    r = order.rates[code]
    name = CATEGORIES[code]
    lines = [f"## {n}. {name} [category {code}]", "", f"{n}.1 Applicability. {_APPLIES[code]}", ""]
    if code == "KJ":
        units = kj_flat_units(order)
        lines += [
            f"{n}.2 Flat monthly charge: {rs(r.kj_monthly_paise)} per month, which covers "
            f"consumption up to {units} units in the month.",
            "",
            f"{n}.3 Units consumed beyond {units} in a month are billed at the Domestic (LT-D) "
            f"energy charges in clause {FIRST_SECTION + 1}.2, starting from the first slab:",
            "",
            _slab_table(order.rates["DOM"].slabs),
            "",
            f"{n}.4 Fixed charge: none.",
            "",
            f"{n}.5 Electricity duty: {pct(r.duty_pct)} of the energy charge, including the flat "
            "monthly charge.",
        ]
        return "\n".join(lines)
    fixed_name = "Demand charge" if code == "HT" else "Fixed charge"
    basis = "contract demand" if code == "HT" else "sanctioned load"
    duty = (
        f"{pct(r.duty_pct)} of the energy charge."
        if r.duty_pct
        else "none; no electricity duty is levied on this category."
    )
    lines += [
        f"{n}.2 Energy charge, per unit (kWh) consumed in the month:",
        "",
        _slab_table(r.slabs),
        "",
        f"{n}.3 {fixed_name}: {rs(r.fixed_paise_per_kw)} per kW of {basis} per month, subject to "
        f"a minimum of {minimum_kw(order)} kW. A fraction of a kW is charged pro rata.",
        "",
        f"{n}.4 Electricity duty: {duty}",
    ]
    if code == "DOM":
        amounts = "; ".join(
            f"{kw} kW: {rs(charges(order, code, 0, float(kw), 'smart').fixed)}"
            for kw in ILLUSTRATION_LOADS_KW
        )
        lines += [
            "",
            f"{n}.5 Fixed charge per month for common domestic sanctioned loads: {amounts}.",
        ]
    if code == "GP" and order in CHARGING_ORDERS:
        lines += [
            "",
            f"### {n}.5 Public charging stations for electric vehicles (EV)",
            "",
            f"{n}.5.1 Public charging stations for electric vehicles (EV) are supplied and billed "
            f"under the {name} (GP) category, at the GP energy charge, fixed charge and "
            f"electricity duty in clauses {n}.2 to {n}.4 of this Order.",
            "",
            f"{n}.5.2 No separate time-of-day or night-time rate is notified for EV charging "
            "stations in this Order.",
        ]
    return "\n".join(lines)


def _breakdown(order: TariffOrder, code: str, units: int) -> list[str]:
    slabs = order.rates[code].slabs
    lines: list[str] = []
    floor, total = 0, 0
    for i, slab in enumerate(slabs):
        top = units if slab.up_to_kwh is None else min(units, slab.up_to_kwh)
        if top <= floor:
            break
        amount = (top - floor) * slab.paise_per_kwh
        total += amount
        lines.append(
            f"- {slab_label(slabs, i)}: {top - floor} units x {rate(slab.paise_per_kwh)} = "
            f"{rate(amount)}"
        )
        floor = top
    if total != energy_charge(order, code, units):
        raise ValueError("worked example does not match energy_charge")
    return lines


def _example(order: TariffOrder, n: int) -> str:
    c = charges(order, "DOM", EXAMPLE_UNITS, float(EXAMPLE_LOAD_KW), EXAMPLE_METER)
    dom = order.rates["DOM"]
    return "\n".join(
        [
            f"## {n}. Worked example: domestic consumer with a {EXAMPLE_LOAD_KW} kW load",
            "",
            f"{n}.1 A Domestic (LT-D) consumer with a sanctioned load of {EXAMPLE_LOAD_KW} kW and "
            f"a {METER_NAMES[EXAMPLE_METER].lower()} uses {EXAMPLE_UNITS} units in a month "
            f"under this Order.",
            "",
            f"{n}.2 Energy charge:",
            *_breakdown(order, "DOM", EXAMPLE_UNITS),
            f"- Total energy charge: {rate(c.energy)}",
            "",
            f"{n}.3 Fixed charge: {EXAMPLE_LOAD_KW} kW x {rs(dom.fixed_paise_per_kw)} = "
            f"{rate(c.fixed)} per month.",
            "",
            f"{n}.4 Electricity duty: {pct(dom.duty_pct)} of {rate(c.energy)} = {rate(c.duty)}.",
            "",
            f"{n}.5 Meter rent: {rate(c.meter_rent)}.",
            "",
            f"{n}.6 Current month's charges: {rate(c.total)}, before any arrears, delayed "
            "payment surcharge or rebate.",
        ]
    )


def _billing(order: TariffOrder, n: int) -> str:
    return "\n".join(
        [
            f"## {n}. Billing, due date, rebate and delayed payment surcharge",
            "",
            f"{n}.1 Due date: every bill is payable within {order.due_days} days of the bill "
            "date. The due date is printed on the bill.",
            "",
            f"{n}.2 Prompt payment rebate: a consumer who pays the full amount payable on or "
            f"before the due date earns a rebate of {pct(order.prompt_rebate_pct)} of the energy "
            "charge of that bill. The rebate is credited in the next bill.",
            "",
            f"{n}.3 Delayed payment surcharge (DPS): {pct(order.dps_pct_per_month)} per month on "
            "the arrears that remain unpaid when the next bill is raised.",
            "",
            f"{n}.4 Electricity duty is levied on the energy charge only. It is not levied on "
            "the fixed charge, meter rent or delayed payment surcharge.",
            "",
            f"{n}.5 A bill raised on average consumption because the meter could not be read is "
            "adjusted on the next bill with an actual reading, as provided in the Supply Code.",
        ]
    )


def _meter_rent(order: TariffOrder, n: int) -> str:
    rows = ["| Meter type | Meter rent per month |", "|---|---|"]
    rows += [
        f"| {METER_NAMES[kind]} | {rs(paise) if paise else 'Nil'} |"
        for kind, paise in order.meter_rent_paise.items()
    ]
    return "\n".join(
        [
            f"## {n}. Meter rent",
            "",
            f"{n}.1 Where the meter is supplied by {ORG_SHORT}, meter rent is charged every "
            "month in all categories as follows:",
            "",
            *rows,
            "",
            f"{n}.2 No meter rent is charged where the consumer has supplied the meter.",
        ]
    )


def _changes(new: TariffOrder, old: TariffOrder, n: int) -> str:
    rows = ["| Category | Item | 2025-26 order | 2026-27 order |", "|---|---|---|---|"]
    changed: list[str] = []
    unchanged: list[str] = []
    for code, name in CATEGORIES.items():
        a, b = old.rates[code], new.rates[code]
        before = len(rows)
        if code == "KJ" and a.kj_monthly_paise != b.kj_monthly_paise:
            rows.append(
                f"| {name} | Flat monthly charge | {rs(a.kj_monthly_paise)} | "
                f"{rs(b.kj_monthly_paise)} |"
            )
        if [s.up_to_kwh for s in a.slabs] != [s.up_to_kwh for s in b.slabs]:
            raise ValueError(f"slab boundaries changed for {code}: write that change by hand")
        if code != "KJ":
            for i, (sa, sb) in enumerate(zip(a.slabs, b.slabs, strict=True)):
                if sa.paise_per_kwh != sb.paise_per_kwh:
                    rows.append(
                        f"| {name} | Energy charge, {slab_label(b.slabs, i).lower()} | "
                        f"{rate(sa.paise_per_kwh)} | {rate(sb.paise_per_kwh)} |"
                    )
        if a.fixed_paise_per_kw != b.fixed_paise_per_kw:
            item = "Demand charge per kW" if code == "HT" else "Fixed charge per kW"
            rows.append(
                f"| {name} | {item} per month | {rs(a.fixed_paise_per_kw)} | "
                f"{rs(b.fixed_paise_per_kw)} |"
            )
        if a.duty_pct != b.duty_pct:
            rows.append(f"| {name} | Electricity duty | {pct(a.duty_pct)} | {pct(b.duty_pct)} |")
        (changed if len(rows) > before else unchanged).append(name)
    general: list[str] = []
    for label, x, y in (
        ("Due period", f"{old.due_days} days", f"{new.due_days} days"),
        ("Prompt payment rebate", pct(old.prompt_rebate_pct), pct(new.prompt_rebate_pct)),
        ("Delayed payment surcharge", pct(old.dps_pct_per_month), pct(new.dps_pct_per_month)),
    ):
        if x != y:
            rows.append(f"| All categories | {label} | {x} | {y} |")
        else:
            general.append(f"{label.lower()} ({y})")
    rent_same = old.meter_rent_paise == new.meter_rent_paise
    if rent_same:
        general.append("meter rent")
    return "\n".join(
        [
            f"## {n}. Changes from the 2025-26 order",
            "",
            f"{n}.1 This Order replaces the Retail Supply Tariff Order 2025-26 from "
            f"{day(new.effective_from)}. The charges that changed are:",
            "",
            *rows,
            "",
            f"{n}.2 Categories whose charges changed: {', '.join(changed)}.",
            "",
            f"{n}.3 Categories with no change in any charge: {', '.join(unchanged) or 'none'}.",
            "",
            f"{n}.4 Unchanged for all categories: {', '.join(general)}. Slab boundaries are the "
            "same as in the 2025-26 order.",
        ]
    )


def _order(order: TariffOrder, previous: TariffOrder | None, version: int) -> Document:
    year = fy(order)
    later = ORDER_2026 if order is ORDER_2025 else None
    until = (
        f" to {day(later.effective_from - timedelta(days=1))}; replaced by the "
        f"{fy(later)} order from {day(later.effective_from)}"
        if later
        else ""
    )
    in_force = f"Order {year}. In force for consumption from {day(order.effective_from)}{until}."
    earlier = (
        " Consumption before that date is also billed under this Order."
        if previous is None
        else f" Consumption before that date remains billed under the {fy(previous)} order."
    )
    codes = list(CATEGORIES)
    n_rent = FIRST_SECTION + len(codes)
    parts = [
        f"Retail Supply Tariff Order {year} for {ORG_NAME}. Order code {order.code}. Issued by "
        "the State Electricity Regulatory Commission (synthetic) for the retail supply of "
        "electricity by the licensee in its area of supply in Odisha.",
        "",
        "## 1. Short title, application and commencement",
        "",
        f"1.1 This Order may be called the Retail Supply Tariff Order {year}.",
        "",
        f"1.2 It applies to energy consumed on or after {day(order.effective_from)}.{earlier}"
        + (f" It remains in force until the {fy(later)} order takes effect." if later else ""),
        "",
        "1.3 All charges are in Indian Rupees (Rs). A unit means one kilowatt-hour (kWh).",
        "",
        "## 2. General conditions",
        "",
        "2.1 The tariff for each category is the energy charge, the fixed or demand charge, "
        "electricity duty and meter rent, as set out in this Order.",
        "",
        "2.2 Energy charges are telescopic: each slab rate applies only to the units within "
        "that slab.",
        "",
        "2.3 The category of a connection is decided by the purpose of use recorded in the "
        "agreement. Where premises are used for more than one purpose, the higher tariff applies "
        "unless the loads are separately metered.",
        "",
        "## 3. Consumer categories",
        "",
        "| Code | Category |",
        "|---|---|",
        *[f"| {code} | {name} |" for code, name in CATEGORIES.items()],
        "",
        *[_category(order, FIRST_SECTION + i, c) + "\n" for i, c in enumerate(codes)],
        _meter_rent(order, n_rent),
        "",
        _billing(order, n_rent + 1),
        "",
        _example(order, n_rent + 2),
    ]
    if previous is not None:
        parts += ["", _changes(order, previous, n_rent + 3)]
    return Document(
        key=TARIFF_KEY,
        title=TARIFF_TITLE,
        version=version,
        supersedes=f"{TARIFF_KEY}@{version - 1}" if version > 1 else None,
        collection=COLLECTION,
        audience=(ALL_STAFF,),
        effective_from=order.effective_from,
        language="en",
        body="\n".join(parts) + "\n",
        in_force=in_force,
        source="templates/tariff.py",
    )
