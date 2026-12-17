"""Seeded-identifier scan: seeds are realistic enough for the masker, are found in any
spelling, and a store that holds only masked text reports zero hits."""

from __future__ import annotations

import re
from pathlib import Path

from utinix.shield.api import FileTarget, SeedSet, mask, mask_with_report, scan_for_identifiers
from utinix.shield.fakes import FakeScanTarget
from utinix.shield.internal.seeded_scan import seed_hits
from utinix.shield.internal.tier0 import verhoeff_valid

SEEDS = SeedSet.for_run("p0-scan")


def bengali(digits: str) -> str:
    return "".join(chr(0x09E6 + int(d)) for d in digits)


def test_seeds_are_stable_and_valid() -> None:
    assert SeedSet.for_run("p0-scan") == SEEDS != SeedSet.for_run("other")
    assert verhoeff_valid(SEEDS.aadhaar)
    assert SEEDS.aadhaar[0] in "23456789"
    assert re.fullmatch(r"[6-9]\d{9}", SEEDS.phone)
    assert re.fullmatch(r"[1-5]\d{9}", SEEDS.consumer_number)
    assert re.fullmatch(r"[A-Z]{3}P[A-Z]\d{4}[A-Z]", SEEDS.pan)


def test_the_masker_catches_every_seed() -> None:
    report = mask_with_report(SEEDS.sentence())
    assert {str(k) for k in report.counts} == {"aadhaar", "phone", "consumer_number", "pan"}
    assert seed_hits(report.text.value, SEEDS) == {}


def test_seeds_are_found_in_any_spelling() -> None:
    a, p = SEEDS.aadhaar, SEEDS.phone
    text = (
        f"{a[:4]}-{a[4:8]}-{a[8:]} | call {p[:5]} {p[5:]} | {bengali(SEEDS.consumer_number)}"
        f" | pan={SEEDS.pan.lower()}"
    )
    assert seed_hits(text, SEEDS) == {"aadhaar": 1, "phone": 1, "consumer_number": 1, "pan": 1}


async def test_scan_reports_counts_per_store(tmp_path: Path) -> None:
    (tmp_path / "app.log").write_text(f"ok\n{mask(SEEDS.sentence()).value}\n", encoding="utf-8")
    leaky = FakeScanTarget("vector_index", ["chunk one", f"note: {SEEDS.sentence()}"])
    reports = await scan_for_identifiers([FileTarget("logs", tmp_path), leaky], SEEDS)
    logs, index = reports
    assert (logs.target, logs.chunks, logs.clean) == ("logs", 1, True)
    assert (index.chunks, index.clean) == (2, False)
    assert dict(index.seed_hits) == {"aadhaar": 1, "phone": 1, "consumer_number": 1, "pan": 1}
    assert index.unmasked["aadhaar"] == 1
    assert SEEDS.aadhaar not in repr(reports)
