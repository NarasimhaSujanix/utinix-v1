"""50,000 consumers, their meters, and the reading routes TrueRead works through."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal

from utinix_synth.world import ids, names
from utinix_synth.world.config import EMAIL_DOMAIN
from utinix_synth.world.geography import Feeder, Network
from utinix_synth.world.staff import Employee

MeterType = Literal["electromechanical", "static", "smart"]
Behaviour = Literal["prompt", "late", "irregular", "defaulter"]

# category: (share, (min kW, max kW), median kWh per month)
_MIX: dict[str, tuple[float, tuple[float, float], int]] = {
    "KJ": (0.08, (0.25, 0.5), 28),
    "DOM": (0.70, (1.0, 8.0), 145),
    "GP": (0.12, (1.0, 20.0), 260),
    "IRR": (0.05, (3.0, 10.0), 420),
    "LTI": (0.03, (5.0, 60.0), 1600),
    "PL": (0.005, (2.0, 10.0), 900),
    "SPP": (0.01, (2.0, 30.0), 700),
    "HT": (0.005, (150.0, 900.0), 42000),
}
ROUTE_SIZE = 300


@dataclass(frozen=True, slots=True)
class Consumer:
    index: int
    number: str
    given_name: str
    surname: str
    category: str
    load_kw: float
    connected: date
    division: str
    section: str
    feeder: str
    dtr: str
    address: str
    mobile: str | None
    email: str | None
    aadhaar_ref: str  # Reference Key only (plan 03 section 5.4); never the Aadhaar number
    meter_serial: str
    meter_type: MeterType
    route: str | None  # None: read remotely (smart meter, HT)
    route_seq: int
    base_kwh: float
    behaviour: Behaviour
    language: str  # bill language: or, hi, bn, en
    vacant_from: int | None  # month index from which the premises are empty (zero use)
    vacant_months: int
    theft_from: int | None  # month index from which the meter is tampered (vigilance cases)

    @property
    def name(self) -> str:
        return f"{self.given_name} {self.surname}"


@dataclass(frozen=True, slots=True)
class Route:
    code: str  # D1S1E1R01
    section: str
    division: str
    reader: str  # employee code of the meter reader
    reading_day: int  # day of the month this route is read (1..25)
    size: int


def build_consumers(  # noqa: PLR0913 - the world's parts
    rng: random.Random,
    *,
    network: Network,
    staff: tuple[Employee, ...],
    total: int,
    first_month: date,
    months: int,
) -> tuple[tuple[Consumer, ...], tuple[Route, ...]]:
    feeders_by_div: dict[str, list[Feeder]] = {}
    for f in network.feeders:
        feeders_by_div.setdefault(f.division, []).append(f)
    dtrs_by_feeder: dict[str, list[str]] = {}
    for t in network.dtrs:
        dtrs_by_feeder.setdefault(t.feeder, []).append(t.code)
    division = {d.code: d for d in network.divisions}
    section_town = {s.code: s for s in network.sections}
    div_weights = {"D1": 0.30, "D2": 0.32, "D3": 0.18, "D4": 0.20}
    categories = list(_MIX)
    shares = [_MIX[c][0] for c in categories]
    window_end = first_month + timedelta(days=31 * months)

    people: list[Consumer] = []
    per_div: dict[str, int] = {}
    for i in range(1, total + 1):
        div = rng.choices(list(div_weights), weights=list(div_weights.values()))[0]
        cat = rng.choices(categories, weights=shares)[0]
        feeders = feeders_by_div[div]
        if cat == "IRR":
            feeders = [f for f in feeders if f.kind in ("agri", "rural")] or feeders
        elif cat in ("LTI", "HT"):
            feeders = [f for f in feeders if f.kind == "industrial"] or feeders
        feeder = rng.choice(feeders)
        section = section_town[feeder.section]
        per_div[div] = per_div.get(div, 0) + 1
        given, surname, _ = names.person(rng, mix=0.15 if "bn" in division[div].languages else 0.06)
        lo, hi = _MIX[cat][1]
        load = (
            round(rng.uniform(lo, hi) * 2) / 2
            if cat != "HT"
            else float(round(rng.uniform(lo, hi), -1))
        )
        meter: MeterType = (
            "smart" if cat == "HT" or rng.random() < 0.20
            else "electromechanical" if rng.random() < 0.12 else "static"
        )  # fmt: skip
        # 90% were connected before the window; the rest join during it (new connections).
        if rng.random() < 0.9:
            connected = first_month - timedelta(days=rng.randint(60, 25 * 365))
        else:
            connected = first_month + timedelta(
                days=rng.randint(0, (window_end - first_month).days - 40)
            )
        vacant_from: int | None = None
        vacant_months = 0
        vacant_share = 0.03 if div == "D2" else 0.012  # planted: more empty premises in D2
        if cat in ("DOM", "GP") and rng.random() < vacant_share:
            vacant_from = rng.randint(2, months - 3)
            vacant_months = rng.randint(3, 8)
        theft_from = (
            rng.randint(4, months - 4)
            if cat in ("DOM", "GP", "LTI") and rng.random() < 0.003
            else None
        )
        roll = rng.random()
        behaviour: Behaviour = (
            "prompt"
            if roll < 0.60
            else "late"
            if roll < 0.85
            else "irregular"
            if roll < 0.95
            else "defaulter"
        )
        dtr = rng.choice(dtrs_by_feeder[feeder.code])
        size = min(2.0, load / max(lo, 1.0)) ** 0.25
        base = _MIX[cat][2] * rng.lognormvariate(0, 0.45) * size
        language = rng.choices(
            division[div].languages, weights=[6, 2, 1][: len(division[div].languages)]
        )[0]
        people.append(
            Consumer(
                index=i, number=ids.consumer_number(division[div].digit, i), given_name=given,
                surname=surname, category=cat, load_kw=load, connected=connected, division=div,
                section=section.code, feeder=feeder.code, dtr=dtr,
                address=names.address(rng, section.name, section.pin),
                mobile=ids.mobile(i) if rng.random() < 0.85 else None,
                email=f"consumer{i}@{EMAIL_DOMAIN}" if rng.random() < 0.25 else None,
                aadhaar_ref=f"AREF{rng.getrandbits(64):016X}", meter_serial=ids.meter_serial(i),
                meter_type=meter, route=None, route_seq=0,
                base_kwh=base,
                behaviour=behaviour, language=language, vacant_from=vacant_from,
                vacant_months=vacant_months, theft_from=theft_from,
            )
        )  # fmt: skip
    return _route(rng, people, staff)


def _route(
    rng: random.Random, people: list[Consumer], staff: tuple[Employee, ...]
) -> tuple[tuple[Consumer, ...], tuple[Route, ...]]:
    """Group meters read by hand into routes of about 300 in each section; give each a reader."""
    readers_by_div: dict[str, list[Employee]] = {}
    for e in staff:
        if e.designation == "Meter Reader" and e.status == "active" and e.division:
            readers_by_div.setdefault(e.division, []).append(e)
    by_section: dict[str, list[int]] = {}
    for k, c in enumerate(people):
        if c.route is None and c.meter_type != "smart":
            by_section.setdefault(c.section, []).append(k)
    routes: list[Route] = []
    out = list(people)
    for section, members in sorted(by_section.items()):
        division = out[members[0]].division
        readers = readers_by_div.get(division) or [e for es in readers_by_div.values() for e in es]
        count = max(1, round(len(members) / ROUTE_SIZE))
        for r in range(count):
            chunk = members[r::count]
            reader = readers[(len(routes) + r) % len(readers)]
            code = f"{section}R{r + 1:02d}"
            routes.append(
                Route(code, section, division, reader.code, rng.randint(1, 25), len(chunk))
            )
            for seq, k in enumerate(chunk, start=1):
                c = out[k]
                out[k] = replace(c, route=code, route_seq=seq)
    return tuple(out), tuple(routes)
