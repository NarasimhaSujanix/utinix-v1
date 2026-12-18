"""Dev secrets live outside tmpfs, and an old tmpfs folder is adopted once (#95)."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from utinix_synth import db


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    state, run = tmp_path / "state" / "utinix-dev", tmp_path / "run"
    monkeypatch.setattr(db, "RUNTIME", state)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    return state, run / "utinix-dev"


def test_the_folder_is_not_on_tmpfs() -> None:
    assert db.RUNTIME.name == "utinix-dev"
    assert not db.RUNTIME.is_relative_to("/run")
    assert not db.RUNTIME.is_relative_to("/tmp")  # noqa: S108 - checking it is not used


def test_secrets_left_on_tmpfs_are_adopted_once(folders: tuple[Path, Path]) -> None:
    state, legacy = folders
    legacy.mkdir(parents=True)
    (legacy / "db-admin-password").write_text("matches-the-volume", encoding="utf-8")
    assert db.secret("db-admin-password") == "matches-the-volume"
    assert not (legacy / "db-admin-password").exists()
    assert stat.S_IMODE(state.stat().st_mode) == 0o700
    assert stat.S_IMODE((state / "db-admin-password").stat().st_mode) == 0o600


def test_a_secret_already_in_the_state_folder_wins(folders: tuple[Path, Path]) -> None:
    state, legacy = folders
    state.mkdir(parents=True)
    (state / "db-admin-password").write_text("kept", encoding="utf-8")
    legacy.mkdir(parents=True)
    (legacy / "db-admin-password").write_text("stale", encoding="utf-8")
    assert db.secret("db-admin-password") == "kept"


@pytest.mark.usefixtures("folders")
def test_a_new_secret_is_minted_and_kept() -> None:
    first = db.secret("fresh")
    assert len(first) >= 24
    assert db.secret("fresh") == first
