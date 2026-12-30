"""deploy/pulse/audit-backup.sh against a real audit database: a copy restores with its chain
intact, holds no clear text, and a bad copy or a wrong key restores nothing.

Only `ssh` is replaced, by a script that runs the same command here."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from testcontainers.community.postgres import PostgresContainer

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform == "win32", reason="the script runs on the Spark (Linux)"),
]

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "deploy" / "pulse" / "audit-backup.sh"


@dataclass
class Box:
    home: Path
    env: dict[str, str]

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        bash = shutil.which("bash") or "bash"
        return subprocess.run(  # noqa: S603 - the script under test, fixed arguments
            [bash, str(SCRIPT), *args], env=self.env, capture_output=True, text=True, check=False
        )

    @property
    def metric(self) -> Path:
        return self.home / "state" / "textfile" / "utinix_audit_backup.prom"

    def copy(self) -> Path:
        (found,) = (self.home / "copies").glob("*/*.cms")
        return found


@pytest.fixture
def box(pg_container: PostgresContainer, tmp_path: Path) -> Iterator[Box]:
    name = f"audit_{uuid.uuid4().hex[:12]}"
    server = create_engine(pg_container.get_connection_url(), isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
    engine = create_engine(server.url.set(database=name))
    config = Config(str(ROOT / "backend" / "migrations" / "audit" / "alembic.ini"))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        conn.execute(
            text(
                "INSERT INTO audit.audit_event (org_id, actor_kind, action, object_type, outcome) "
                "SELECT :o, 'system', 'canary.row', 'test.object', 'success' "
                "FROM generate_series(1, 20)"
            ),
            {"o": uuid.uuid4()},
        )
    shims = tmp_path / "bin"
    shims.mkdir()
    (shims / "ssh").write_text('#!/bin/sh\nfor last in "$@"; do :; done\nexec sh -c "$last"\n')
    (shims / "ssh").chmod(0o755)
    for key in ("holder", "other"):
        subprocess.run(  # noqa: S603 - fixed arguments
            ["openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-subj", "/CN=test",  # noqa: S607
             "-keyout", str(tmp_path / f"{key}.key"), "-out", str(tmp_path / f"{key}.crt")],
            check=True, capture_output=True,
        )  # fmt: skip
    settings = tmp_path / "audit-backup.env"
    settings.write_text(
        f"UTINIX_AUDIT_BACKUP_TARGET=me@second:{tmp_path}/copies\n"
        f"UTINIX_AUDIT_BACKUP_CERT={tmp_path}/holder.crt\n"
    )
    yield Box(
        tmp_path,
        {
            **os.environ,
            "PATH": f"{shims}:{os.environ['PATH']}",
            "UTINIX_AUDIT_BACKUP_ENV": str(settings),
            "UTINIX_STATE_DIR": str(tmp_path / "state"),
            "UTINIX_AUDIT_DB_CONTAINER": str(pg_container.get_wrapped_container().id),
            "UTINIX_AUDIT_DB_USER": pg_container.username,
            "UTINIX_AUDIT_DB": name,
        },
    )
    engine.dispose()
    with server.connect() as conn:
        for db in (name, f"{name}_drill"):
            conn.execute(text(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"))
    server.dispose()


def test_a_copy_is_encrypted_and_restores_with_its_chain(box: Box) -> None:
    made = box.run("run")
    assert made.returncode == 0, made.stderr
    assert "last_success_timestamp_seconds 1" in box.metric.read_text()
    assert b"canary.row" not in box.copy().read_bytes()
    assert not list((box.home / "copies").glob("*.part"))
    drill = f"{box.env['UTINIX_AUDIT_DB']}_drill"
    back = box.run("restore", str(box.copy()), str(box.home / "holder.key"), drill)
    assert back.returncode == 0, back.stderr
    assert "20 rows or more" in back.stdout


def test_a_restore_never_writes_over_a_database_that_exists(box: Box) -> None:
    assert box.run("run").returncode == 0
    live = box.env["UTINIX_AUDIT_DB"]
    refused = box.run("restore", str(box.copy()), str(box.home / "holder.key"), live)
    assert refused.returncode != 0
    assert "was not created" in refused.stderr


@pytest.mark.parametrize("fault", ["wrong key", "changed copy"])
def test_a_wrong_key_or_a_changed_copy_restores_nothing(box: Box, fault: str) -> None:
    assert box.run("run").returncode == 0
    key = "other" if fault == "wrong key" else "holder"
    if fault == "changed copy":
        data = bytearray(box.copy().read_bytes())
        data[len(data) // 2] ^= 1
        box.copy().write_bytes(data)
    drill = f"{box.env['UTINIX_AUDIT_DB']}_drill"
    assert box.run("restore", str(box.copy()), str(box.home / f"{key}.key"), drill).returncode != 0
    # The name is free again: nothing half restored was left behind.
    left = box.run("restore", str(box.copy()), str(box.home / f"{key}.key"), drill)
    assert "already exists" not in left.stderr


def test_a_failed_run_does_not_look_like_a_backup(box: Box) -> None:
    box.env["UTINIX_AUDIT_DB_CONTAINER"] = "no-such-container"
    assert box.run("run").returncode != 0
    assert not box.metric.exists()
