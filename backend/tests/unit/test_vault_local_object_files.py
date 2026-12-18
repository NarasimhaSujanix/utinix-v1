"""The folder store keeps originals private to the service account (#90, I-6)."""

from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path

import pytest

from utinix.vault.internal.objects import _FolderBytes  # pyright: ignore[reportPrivateUsage] - the byte layer has no public seam

POSIX = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes; Windows uses ACLs")
KEY = "sha256/ab/cd/abcd"


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@POSIX
def test_new_root_folders_and_files_are_private(tmp_path: Path) -> None:
    root = tmp_path / "objects"
    store = _FolderBytes(root)
    asyncio.run(store.write("ut-quarantine", KEY, b"Aadhaar on page 2"))
    assert mode(root) == 0o700
    assert mode(root / "sha256") == 0o700
    assert mode(root / KEY) == 0o600


@POSIX
def test_an_existing_open_root_is_tightened(tmp_path: Path) -> None:
    root = tmp_path / "objects"
    root.mkdir()
    root.chmod(0o775)  # how Spark A's folder was made, with the default umask
    _FolderBytes(root)
    assert mode(root) == 0o700


def test_a_size_mismatch_is_refused_before_reading(tmp_path: Path) -> None:
    store = _FolderBytes(tmp_path / "objects")
    asyncio.run(store.write("ut-quarantine", KEY, b"twelve bytes"))
    assert asyncio.run(store.read("ut-quarantine", KEY, 12)) == b"twelve bytes"
    with pytest.raises(ValueError, match="size"):
        asyncio.run(store.read("ut-quarantine", KEY, 11))
