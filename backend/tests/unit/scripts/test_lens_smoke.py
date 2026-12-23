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
_PROSE = "Tariff terms apply to every consumer in the licensed distribution area. " * 12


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
    (folder / "sub").mkdir(parents=True)
    (folder / "note.txt").write_text(
        f"Notice\n\nThe holder's Aadhaar {AADHAAR} is on file. {_PROSE}", encoding="utf-8"
    )
    (folder / "table.csv").write_text(
        f"remark,amount\nAadhaar {AADHAAR} verified,100\n" + f"{_PROSE},200\n", encoding="utf-8"
    )
    (folder / "blob.zip").write_bytes(b"PK\x03\x04" + b"\x00" * 40)
    (folder / "sub" / "nested.txt").write_text(f"Nested notice. {_PROSE}", encoding="utf-8")
    (folder / ".hidden.txt").write_text(_PROSE, encoding="utf-8")
    return folder


def _folders(out: Path) -> dict[str, Path]:
    return {p.name.split("_", 1)[1]: p for p in out.iterdir() if p.is_dir()}


def test_harness_writes_outputs_without_the_identifier(source: Path, tmp_path: Path) -> None:
    smoke = _load()
    out = tmp_path / "out"
    rows = asyncio.run(smoke.run(source, out, env={}))

    # Recursive; the hidden file is skipped; the nested file's folder carries its relative path.
    assert {r.name for r in rows} == {"note.txt", "table.csv", "blob.zip", "sub/nested.txt"}
    folders = _folders(out)
    assert "sub_nested.txt" in folders
    for name in ("note.txt", "table.csv"):
        for part in ("03_masked.txt", "04_chunks.txt", "outcome.txt"):
            text = (folders[name] / part).read_text(encoding="utf-8")
            assert AADHAAR not in text
            assert AADHAAR.replace(" ", "") not in text
        assert not (folders[name] / "01_extracted.txt").exists()  # raw dumps are opt-in
    assert "S4" in (folders["note.txt"] / "03_masked.txt").read_text(encoding="utf-8")

    with (out / "summary.csv").open(newline="", encoding="utf-8") as handle:
        table = list(csv.DictReader(handle))
    assert {"ingest_ms", "ms_extract", "ms_mask", "ms_chunk", "extractor"} <= set(table[0])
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
    with pytest.raises(ValueError, match="limit"):
        asyncio.run(smoke.run(source, out, limit=0, env={}))


def test_out_inside_the_repo_is_refused(
    source: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    smoke = _load()
    inside = smoke.REPO_ROOT / "backend" / "lens_smoke_must_not_exist"
    assert smoke.main([str(source), "--out", str(inside)]) == 2
    assert not inside.exists()
    assert "Traceback" not in capsys.readouterr().err
    smoke.check_out(smoke.REPO_ROOT / "narasimha" / "x")  # the ignored folder is allowed
    smoke.check_out(tmp_path / "elsewhere")  # outside the repo is allowed


def test_one_bad_file_does_not_stop_the_run(
    source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    smoke = _load()
    real = smoke._read

    def flaky(path: Path) -> bytes:
        if path.name == "note.txt":
            raise PermissionError(str(path))  # the message must never be recorded
        return real(path)

    monkeypatch.setattr(smoke, "_read", flaky)
    out = tmp_path / "out"
    rows = asyncio.run(smoke.run(source, out, env={}))
    by_name = {r.name: r for r in rows}
    assert by_name["note.txt"].state == "harness_error"
    assert by_name["note.txt"].detail == "PermissionError"
    assert by_name["table.csv"].state == "succeeded"
    assert (out / "throughput.txt").is_file()
    assert (out / "summary.csv").read_text(encoding="utf-8").count("note.txt") == 1  # file column
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert "note.txt" not in captured.err
