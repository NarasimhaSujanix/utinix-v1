"""Worker start-up hardening: the database URL file, its validation, and a non-dumpable parent."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from utinix_server import hardening
from utinix_server.hardening import (
    DB_URL_ENV,
    DB_URL_FILE_ENV,
    DatabaseConfigError,
    database_url_or_exit,
    read_db_url_file,
    resolve_database_url,
    validate_db_url,
)

URL = "postgresql://u:SECRETPW@127.0.0.1:1/x"


def _secret(tmp_path: Path, text: bytes, name: str = "db.url") -> Path:
    path = tmp_path / name
    path.write_bytes(text)
    if os.name == "posix":
        path.chmod(0o600)
    return path


def test_db_url_file_route_and_env_var_popped(tmp_path: Path) -> None:
    secret = _secret(tmp_path, URL.encode() + b"\n")
    assert resolve_database_url({DB_URL_FILE_ENV: str(secret)}) == URL
    both = {DB_URL_FILE_ENV: str(secret), DB_URL_ENV: "postgresql://u:other@h/y"}
    assert resolve_database_url(both) == URL  # the file wins
    assert DB_URL_ENV not in both, "popped as soon as it is read"
    env = {DB_URL_ENV: "postgresql://u:pw@127.0.0.1:1/y"}
    assert resolve_database_url(env) == "postgresql://u:pw@127.0.0.1:1/y"
    assert DB_URL_ENV not in env
    empty = _secret(tmp_path, b"\n", "empty.url")
    with pytest.raises(DatabaseConfigError, match="empty"):
        resolve_database_url({DB_URL_FILE_ENV: str(empty)})


def test_no_url_at_all_and_no_fallback_from_a_bad_file(tmp_path: Path) -> None:
    with pytest.raises(DatabaseConfigError, match=DB_URL_FILE_ENV):
        resolve_database_url({})
    missing = {DB_URL_FILE_ENV: str(tmp_path / "gone"), DB_URL_ENV: URL}
    with pytest.raises(DatabaseConfigError, match="refused") as caught:
        resolve_database_url(missing)  # asked for a file: never falls back to the variable
    assert "SECRETPW" not in str(caught.value)


@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_an_empty_url_file_variable_is_a_config_error_not_unset(blank: str) -> None:
    env = {DB_URL_FILE_ENV: blank, DB_URL_ENV: URL}
    with pytest.raises(DatabaseConfigError, match="empty"):
        resolve_database_url(env)  # fail closed: never falls back to the plain variable
    assert DB_URL_ENV not in env


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits")
def test_db_url_file_must_be_owner_only(tmp_path: Path) -> None:
    secret = _secret(tmp_path, URL.encode() + b"\n")
    secret.chmod(0o644)
    with pytest.raises(PermissionError):
        read_db_url_file(str(secret))
    with pytest.raises(DatabaseConfigError, match="refused") as caught:
        resolve_database_url({DB_URL_FILE_ENV: str(secret)})
    assert "SECRETPW" not in str(caught.value)


def test_exit_2_for_a_url_file_with_a_nul(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """An environment variable cannot hold NUL, a file can."""
    secret = _secret(tmp_path, b"postgresql://u:SECRET\x00x@127.0.0.1:5432/db\n")
    with pytest.raises(SystemExit) as caught:
        database_url_or_exit({DB_URL_FILE_ENV: str(secret)})
    assert caught.value.code == 2
    assert "SECRET" not in caplog.text


@pytest.mark.parametrize(
    "good",
    [
        "postgresql://u:p@h:5432/db",
        "postgres://h/db",
        " postgresql://h/db\n",
        "postgresql:///db?host=/var/run/postgresql",
    ],
)
def test_well_formed_urls_pass(good: str) -> None:
    assert validate_db_url(good) == good.strip()


@pytest.mark.parametrize(
    "bad",
    [
        "postgresql//admin:SECRETPW@db.example/x",  # the "://" lost its colon
        "mysql://u:p@h/db",
        "postgresql://u:p@h",  # no database
        "postgresql://u:p@h:99999/db",
        "postgresql://u:p@h:notaport/db",
        "postgresql://u:p@h/db\x00",
        "postgresql://u:p@h/db\x1b[0m",
        "postgresql://u:p@h/db?host=",  # an empty host overrides the URL's own
        "postgresql:///db",  # no host anywhere
        "",
    ],
)
def test_malformed_urls_are_refused_without_echo(bad: str) -> None:
    with pytest.raises(DatabaseConfigError) as caught:
        validate_db_url(bad)
    assert "SECRETPW" not in str(caught.value)
    assert "invalid" in str(caught.value)


_PROBE = """
import os, subprocess, sys
from utinix_server.hardening import harden_parent
if sys.argv[1] == "harden":
    harden_parent()
child = (
    "import os\\n"
    "try:\\n"
    "    data = open(f'/proc/{os.getppid()}/environ', 'rb').read()\\n"
    "except PermissionError:\\n"
    "    data = b''\\n"
    "print(b'SECRETXYZ' in data)\\n"
)
done = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, check=True)
sys.stdout.write(done.stdout)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="/proc environ: Linux")
def test_child_cannot_read_the_parent_environment(tmp_path: Path) -> None:
    """Control: a same-user child reads the parent's start-up environment. After
    `harden_parent` it cannot."""
    script = tmp_path / "probe.py"
    script.write_text(_PROBE, encoding="utf-8")
    src = str(Path(hardening.__file__).parents[1])
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": src, "PROBE_NEEDLE": "SECRETXYZ"}

    def launch(mode: str) -> str:
        done = subprocess.run(  # noqa: S603 - our own interpreter and a script from tmp_path
            [sys.executable, str(script), mode],
            capture_output=True, text=True, check=True, timeout=60, env=env,
        )  # fmt: skip
        return done.stdout.strip()

    assert launch("plain") == "True", "the control must see the needle, or the probe proves nothing"
    assert launch("harden") == "False"


def test_hardening_is_a_no_op_off_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hardening.sys, "platform", "win32")
    hardening.harden_parent()  # would raise on a libc without prctl if it tried
