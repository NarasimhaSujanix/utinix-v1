"""The dev smoke harness runs on tiny synthetic files and never writes a raw identifier."""

from __future__ import annotations

import asyncio
import csv
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

AADHAAR = "2345 6789 0124"  # Verhoeff-valid
_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "lens_smoke.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("lens_smoke", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["lens_smoke"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "note.txt").write_text(
        f"Notice\n\nThe holder's Aadhaar {AADHAAR} is on file. " + "Tariff terms apply. " * 30,
        encoding="utf-8",
    )
    (folder / "table.csv").write_text(
        f"remark,amount\nAadhaar {AADHAAR} verified,100\nplain row,200\n", encoding="utf-8"
    )
    (folder / "blob.zip").write_bytes(b"PK\x03\x04" + b"\x00" * 40)
    return folder


def test_harness_writes_outputs_without_the_identifier(source: Path, tmp_path: Path) -> None:
    smoke = _load()
    out = tmp_path / "out"
    rows = asyncio.run(smoke.run(source, out, env={}))

    assert {r.name for r in rows} == {"note.txt", "table.csv", "blob.zip"}
    folders = {p.name.split("_", 1)[1]: p for p in out.iterdir() if p.is_dir()}
    for name in ("note.txt", "table.csv"):
        folder = folders[name]
        for part in ("03_masked.txt", "04_chunks.txt", "outcome.txt"):
            assert (folder / part).is_file()
            assert AADHAAR not in (folder / part).read_text(encoding="utf-8")
            assert AADHAAR.replace(" ", "") not in (folder / part).read_text(encoding="utf-8")
        assert not (folder / "01_extracted.txt").exists()  # raw dumps are opt-in
    assert (folders["blob.zip"] / "outcome.txt").is_file()

    with (out / "summary.csv").open(newline="", encoding="utf-8") as handle:
        table = list(csv.DictReader(handle))
    assert {"ingest_ms", "ms_parse", "ms_mask", "ms_chunk", "extractor"} <= set(table[0])
    by_name = {r["file"]: r for r in table}
    assert by_name["note.txt"]["state"] == "succeeded"
    assert by_name["note.txt"]["redactions"] != "0"
    assert by_name["blob.zip"]["state"] == "quarantined"
    throughput = (out / "throughput.txt").read_text(encoding="utf-8")
    assert "S4" in throughput.splitlines()[0]
    assert "Extrapolation" in throughput
    assert "cold" in throughput


def test_raw_limit_and_only_options(source: Path, tmp_path: Path) -> None:
    smoke = _load()
    out = tmp_path / "out"
    rows = asyncio.run(smoke.run(source, out, raw=True, limit=1, only="*.txt", env={}))
    assert [r.name for r in rows] == ["note.txt"]
    folder = next(p for p in out.iterdir() if p.is_dir())
    assert AADHAAR in (folder / "01_extracted.txt").read_text(encoding="utf-8")
