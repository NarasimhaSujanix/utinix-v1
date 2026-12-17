"""Seeded-identifier scan (P0): prove that no identifier survives into storage.

Synthetic identifiers (valid Aadhaar check digit, phone, consumer number, PAN) are generated
from a run name and pushed through the real request path. Afterwards every store the request
touched (database rows, vector index, logs, traces, backups) is read through a ``ScanTarget``
and searched for the seeds in any spelling: spaced, dashed, Indian digits. The target is zero
hits. The scan also counts identifiers that the Tier-0 rules would have masked, so a leak of a
real number shows up even without a seed. Reports hold counts only, never the text (I-1).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import random
import re
import unicodedata
from collections import Counter
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from utinix.shield.internal.tier0 import mask_text, verhoeff_valid
from utinix.shield.ports import ScanTarget

_DIGIT_RUN = re.compile(r"\d(?:[\s\-./]{0,2}\d)+")
_ALNUM_RUN = re.compile(r"[A-Za-z0-9]{10,}")


@dataclass(frozen=True, slots=True)
class SeedSet:
    """Synthetic identifiers for one scan run, the same for the same ``run`` name."""

    aadhaar: str
    phone: str
    consumer_number: str
    pan: str

    @classmethod
    def for_run(cls, run: str) -> SeedSet:
        rng = random.Random(f"utinix-seed:{run}")  # noqa: S311 - test data, not a secret

        def digits(n: int) -> str:
            return "".join(rng.choice("0123456789") for _ in range(n))

        body = rng.choice("23456789") + digits(10)
        aadhaar = next(body + d for d in "0123456789" if verhoeff_valid(body + d))
        letters = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(4))
        pan = f"{letters[:3]}P{letters[3]}{digits(4)}{rng.choice('ABCDEFGHJKLMNPQRSTUVWXYZ')}"
        return cls(aadhaar, rng.choice("6789") + digits(9), rng.choice("12345") + digits(9), pan)

    def items(self) -> Mapping[str, str]:
        return {
            "aadhaar": self.aadhaar,
            "phone": self.phone,
            "consumer_number": self.consumer_number,
            "pan": self.pan,
        }

    def sentence(self) -> str:
        """A message that carries every seed, for pushing through the request path."""
        return (
            f"My Aadhaar is {self.aadhaar[:4]} {self.aadhaar[4:8]} {self.aadhaar[8:]}, phone "
            f"+91 {self.phone}, consumer no {self.consumer_number}, PAN {self.pan}."
        )


@dataclass(frozen=True, slots=True)
class FileTarget:
    """Text files under a folder, such as exported logs or a restored backup."""

    name: str
    root: Path
    pattern: str = "**/*"

    async def chunks(self) -> AsyncIterator[str]:
        for path in sorted(self.root.glob(self.pattern)):
            if path.is_file():
                yield path.read_text(encoding="utf-8", errors="replace")


@dataclass(frozen=True, slots=True)
class TargetReport:
    target: str
    chunks: int
    seed_hits: Mapping[str, int]  # seed kind -> count
    unmasked: Mapping[str, int]  # identifier kind -> count

    @property
    def clean(self) -> bool:
        return not self.seed_hits and not self.unmasked


def seed_hits(text: str, seeds: SeedSet) -> Counter[str]:
    flat = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)
    runs = [re.sub(r"\D", "", m[0]) for m in _DIGIT_RUN.finditer(flat)]
    words = [m[0].upper() for m in _ALNUM_RUN.finditer(flat)]
    hits: Counter[str] = Counter()
    for kind, seed in seeds.items().items():
        pool = words if kind == "pan" else runs
        hits[kind] += sum(seed in item for item in pool)
    return +hits


async def scan(targets: Sequence[ScanTarget], seeds: SeedSet) -> list[TargetReport]:
    reports: list[TargetReport] = []
    for target in targets:
        count, hits, unmasked = 0, Counter[str](), Counter[str]()
        async for chunk in target.chunks():
            count += 1
            hits += seed_hits(chunk, seeds)
            unmasked.update({str(k): v for k, v in mask_text(chunk).counts.items()})
        reports.append(
            TargetReport(target.name, count, MappingProxyType(hits), MappingProxyType(+unmasked))
        )
    return reports
