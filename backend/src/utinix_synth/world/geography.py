"""The network: one circle, 4 divisions, 12 sub-divisions, 36 sections, ~180 feeders, ~4,500 DTRs.

Town and locality names are real Odisha places used only as geography; the utility is invented.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Literal

FeederKind = Literal["urban", "rural", "industrial", "agri"]


@dataclass(frozen=True, slots=True)
class Division:
    code: str  # D1..D4
    digit: int
    name: str
    town: str
    pin: int
    languages: tuple[str, ...]  # main languages of staff and consumers here


@dataclass(frozen=True, slots=True)
class Subdivision:
    code: str  # D1S1
    division: str
    name: str


@dataclass(frozen=True, slots=True)
class Section:
    code: str  # D1S1E1
    subdivision: str
    division: str
    name: str
    pin: int


@dataclass(frozen=True, slots=True)
class Feeder:
    code: str  # D1S1E1F1
    section: str
    division: str
    name: str
    kind: FeederKind
    technical_loss: float  # share of energy lost in wires and transformers
    theft_loss: float  # share stolen (unbilled); planted high on one feeder


@dataclass(frozen=True, slots=True)
class Dtr:
    code: str
    feeder: str
    kva: int


CIRCLE = ("C1", "Cuttack Electrical Circle")

_Sub = tuple[str, tuple[str, str, str]]  # sub-division name, its three sections
_PLAN: tuple[tuple[str, str, int, tuple[str, ...], tuple[_Sub, ...]], ...] = (
    ("Cuttack City", "Cuttack", 753001, ("or", "bn", "hi"), (
        ("Cuttack Sadar", ("Buxi Bazar", "Chandni Chowk", "Badambadi")),
        ("Cuttack East", ("Bidanasi", "Jobra", "Tulasipur")),
        ("Choudwar", ("Choudwar", "Charbatia", "Nergundi")),
    )),
    ("Bhubaneswar North", "Bhubaneswar", 751001, ("or", "hi", "en"), (
        ("Saheed Nagar", ("Saheed Nagar", "Satya Nagar", "Vani Vihar")),
        ("Chandrasekharpur", ("Chandrasekharpur", "Nayapalli", "Patia")),
        ("Mancheswar", ("Mancheswar", "Rasulgarh", "Palasuni")),
    )),
    ("Dhenkanal", "Dhenkanal", 759001, ("or",), (
        ("Dhenkanal Town", ("Dhenkanal Town", "Kunjakanta", "Mahisapat")),
        ("Kamakhyanagar", ("Kamakhyanagar", "Bhuban", "Parjang")),
        ("Hindol", ("Hindol", "Rasol", "Gondia")),
    )),
    ("Puri", "Puri", 752001, ("or", "bn", "hi"), (
        ("Puri Town", ("Grand Road", "Swargadwar", "Baliapanda")),
        ("Pipili", ("Pipili", "Delang", "Satyabadi")),
        ("Nimapara", ("Nimapara", "Kakatpur", "Gop")),
    )),
)  # fmt: skip

_KIND_BY_DIVISION: dict[str, tuple[FeederKind, ...]] = {
    "D1": ("urban", "urban", "urban", "industrial", "rural"),
    "D2": ("urban", "urban", "urban", "urban", "industrial"),
    "D3": ("rural", "rural", "agri", "agri", "urban"),
    "D4": ("urban", "rural", "agri", "rural", "rural"),
}
HIGH_LOSS_FEEDER = "D3S2E2F4"  # planted: theft makes this feeder's AT&C loss stand out


@dataclass(frozen=True, slots=True)
class Network:
    divisions: tuple[Division, ...]
    subdivisions: tuple[Subdivision, ...]
    sections: tuple[Section, ...]
    feeders: tuple[Feeder, ...]
    dtrs: tuple[Dtr, ...]


def build_network(rng: random.Random) -> Network:
    divisions: list[Division] = []
    subdivisions: list[Subdivision] = []
    sections: list[Section] = []
    feeders: list[Feeder] = []
    dtrs: list[Dtr] = []
    for d, (name, town, pin, languages, subs) in enumerate(_PLAN, start=1):
        dcode = f"D{d}"
        divisions.append(Division(dcode, d, name, town, pin, languages))
        for s, (sub_name, section_names) in enumerate(subs, start=1):
            scode = f"{dcode}S{s}"
            subdivisions.append(Subdivision(scode, dcode, sub_name))
            for e, section_name in enumerate(section_names, start=1):
                ecode = f"{scode}E{e}"
                sections.append(Section(ecode, scode, dcode, section_name, pin + s * 10 + e))
                for f, kind in enumerate(_KIND_BY_DIVISION[dcode], start=1):
                    fcode = f"{ecode}F{f}"
                    technical = {"urban": 0.07, "industrial": 0.05, "rural": 0.11, "agri": 0.13}[
                        kind
                    ]
                    theft = 0.22 if fcode == HIGH_LOSS_FEEDER else rng.uniform(0.01, 0.06)
                    feeders.append(
                        Feeder(fcode, ecode, dcode, f"11kV {section_name}-{f}", kind,
                               round(technical + rng.uniform(-0.015, 0.015), 4), round(theft, 4))
                    )  # fmt: skip
                    for t in range(1, rng.randint(18, 32) + 1):
                        kva = rng.choice((25, 63, 63, 100, 100, 160, 250))
                        dtrs.append(Dtr(f"{fcode}T{t:02d}", fcode, kva))
    return Network(
        tuple(divisions), tuple(subdivisions), tuple(sections), tuple(feeders), tuple(dtrs)
    )
