"""The department key file the #577 sync job writes, as the API reads it (#578)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from utinix.conduit.api import KeyFileError, department_keys_from_file

KEYS = {
    "departments": {
        "Billing": {"internal": "sk-b", "external": "sk-b-ext"},
        "ops": {"internal": "sk-o"},
    }
}


def write(path: Path, payload: object, mode: int = 0o600) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    path.chmod(mode)
    return path


def test_keys_are_found_by_department_case_insensitively(tmp_path: Path) -> None:
    keys = department_keys_from_file(write(tmp_path / "keys.json", KEYS))
    assert keys.key_for("billing", external=False) == "sk-b"
    assert keys.key_for("BILLING", external=True) == "sk-b-ext"
    assert keys.key_for("ops", external=True) is None  # ops may not use Claude
    assert keys.key_for("hr", external=False) is None
    assert keys.key_for(None, external=False) is None


def test_a_file_others_can_read_is_refused_at_start(tmp_path: Path) -> None:
    with pytest.raises(KeyFileError, match="chmod 600"):
        department_keys_from_file(write(tmp_path / "keys.json", KEYS, mode=0o640))


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"departments": []},
        {"departments": {"x": "sk"}},
        {"departments": {"x": {"internal": ""}}},
    ],
)
def test_a_malformed_file_is_refused_at_start(tmp_path: Path, payload: object) -> None:
    with pytest.raises(KeyFileError):
        department_keys_from_file(write(tmp_path / "keys.json", payload))


def test_a_new_sync_run_is_picked_up_without_a_restart(tmp_path: Path) -> None:
    path = write(tmp_path / "keys.json", KEYS)
    keys = department_keys_from_file(path)
    write(path, {"departments": {"hr": {"internal": "sk-h"}}})
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))  # a later mtime
    assert keys.key_for("hr", external=False) == "sk-h"
    assert keys.key_for("billing", external=False) is None


def test_a_broken_rewrite_keeps_the_last_keys_and_logs_no_key(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = write(tmp_path / "keys.json", KEYS)
    keys = department_keys_from_file(path)
    path.write_text("{not json", encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    with caplog.at_level(logging.WARNING):
        assert keys.key_for("billing", external=False) == "sk-b"
    assert "conduit.department_keys.stale" in caplog.text
    assert "sk-b" not in caplog.text
