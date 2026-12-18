"""Connections for the synthetic sources server and the Utinix dev database.

The three source systems (HRMS, billing, TrueRead) are separate databases on their own Postgres
server, ``utinix-sources-db`` on 127.0.0.1:15433, apart from Utinix's own database (15432) the way
the utility's systems are apart from Utinix. Passwords are random, kept in ``RUNTIME``
(``~/.local/state/utinix-dev``, mode 600 files in a 700 folder) and never printed.

Every source database follows the same shape:
- raw tables in domain schemas, readable only by the owner;
- an ``api`` schema of masked views, the only thing the read-only login ``utinix_reader`` can
  select (I-5, I-6), the way a utility DBA would expose a replica;
- ``synth.meta(key, value)`` holding ``loaded_until`` for the live feed.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import time
from collections.abc import Iterable, Sequence
from pathlib import Path

import psycopg
from psycopg import sql

# Dev secrets and state (passwords, the API's HMAC key, the title manifest, the corpus state).
# Not $XDG_RUNTIME_DIR: that is tmpfs, and the database volumes outlive a reboot, so new
# passwords minted after one no longer open them (#95).
RUNTIME = Path(os.environ.get("UTINIX_DEV_STATE") or Path.home() / ".local/state/utinix-dev")
IMAGE = "pgvector/pgvector:0.8.7-pg17"
SOURCES_CONTAINER = "utinix-sources-db"
SOURCES_VOLUME = "utinix-sources-db-data"
SOURCES_PORT = 15433
SOURCE_DATABASES = ("hrms", "billing", "trueread")
READER_ROLE = "utinix_reader"
UTINIX_PORT = 15432  # the dev database from cli/dev_chat.py


def ensure_runtime() -> Path:
    """Create ``RUNTIME`` (mode 700) and adopt what an older checkout left on tmpfs.

    Before #95 the folder was ``$XDG_RUNTIME_DIR/utinix-dev``. Files there that ``RUNTIME`` lacks
    are moved over once, so the secrets that match the running databases are kept.
    """
    RUNTIME.mkdir(parents=True, exist_ok=True)
    RUNTIME.chmod(0o700)
    tmpfs = os.environ.get("XDG_RUNTIME_DIR")
    legacy = Path(tmpfs) / "utinix-dev" if tmpfs else None
    if legacy is not None and legacy.is_dir() and legacy.resolve() != RUNTIME.resolve():
        for old in legacy.iterdir():
            new = RUNTIME / old.name
            if old.is_file() and not new.exists():
                shutil.move(old, new)
                new.chmod(0o600)
    return RUNTIME


def secret(name: str) -> str:
    ensure_runtime()
    path = RUNTIME / name
    if not path.exists():
        path.write_text(secrets.token_urlsafe(24), encoding="utf-8")
        path.chmod(0o600)
    return path.read_text(encoding="utf-8").strip()


def sources_admin_dsn(database: str = "postgres") -> str:
    password = secret("sources-admin-password")
    return f"postgresql://postgres:{password}@127.0.0.1:{SOURCES_PORT}/{database}"


def sources_reader_dsn(database: str) -> str:
    password = secret("sources-reader-password")
    return f"postgresql://{READER_ROLE}:{password}@127.0.0.1:{SOURCES_PORT}/{database}"


def utinix_admin_dsn() -> str:
    """Utinix's dev database as its owner: for the identity sync and the document publish."""
    password = secret("db-admin-password")
    return f"postgresql://postgres:{password}@127.0.0.1:{UTINIX_PORT}/utinix"


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], check=check, capture_output=True, text=True)  # noqa: S603, S607 - fixed argv


def ensure_sources_server() -> None:
    """Start the sources Postgres if needed and make sure the reader login exists."""
    admin = secret("sources-admin-password")
    state = _docker("inspect", "-f", "{{.State.Running}}", SOURCES_CONTAINER, check=False)
    if state.returncode != 0:
        _docker(
            "run", "-d", "--name", SOURCES_CONTAINER, "-p", f"127.0.0.1:{SOURCES_PORT}:5432",
            "-e", f"POSTGRES_PASSWORD={admin}", "-v", f"{SOURCES_VOLUME}:/var/lib/postgresql/data",
            IMAGE, "-c", "max_wal_size=4GB", "-c", "synchronous_commit=off",
        )  # fmt: skip
    elif state.stdout.strip() != "true":
        _docker("start", SOURCES_CONTAINER)
    for _ in range(60):
        ready = _docker("exec", SOURCES_CONTAINER, "pg_isready", "-U", "postgres", check=False)
        if ready.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("the sources database did not become ready")
    time.sleep(1)
    reader = secret("sources-reader-password")
    with psycopg.connect(sources_admin_dsn(), autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (READER_ROLE,)
        ).fetchone()
        verb = sql.SQL("ALTER" if exists else "CREATE")
        conn.execute(
            sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                verb, sql.Identifier(READER_ROLE), sql.Literal(reader)
            )
        )


def recreate_database(name: str) -> None:
    """Drop and create one source database (``reset``). Only the three source names are allowed."""
    if name not in SOURCE_DATABASES:
        raise ValueError(f"not a source database: {name}")
    with psycopg.connect(sources_admin_dsn(), autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def copy_rows(
    conn: psycopg.Connection, table: str, columns: Sequence[str], rows: Iterable[Sequence[object]]
) -> int:
    """Bulk-load rows with COPY (fast: hundreds of thousands of rows a second)."""
    schema, _, name = table.partition(".")
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(schema, name), sql.SQL(", ").join(sql.Identifier(c) for c in columns)
    )
    count = 0
    with conn.cursor() as cur, cur.copy(statement) as copy:
        for row in rows:
            copy.write_row(row)
            count += 1
    return count


META_DDL = """
CREATE SCHEMA IF NOT EXISTS synth;
CREATE TABLE IF NOT EXISTS synth.meta (key text PRIMARY KEY, value text NOT NULL);
"""


def set_meta(conn: psycopg.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO synth.meta (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, value),
    )


def get_meta(conn: psycopg.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM synth.meta WHERE key = %s", (key,)).fetchone()
    return None if row is None else str(row[0])


def grant_reader(conn: psycopg.Connection, database: str) -> None:
    """The reader may connect and select from ``api`` views only; raw schemas stay closed."""
    reader = sql.Identifier(READER_ROLE)
    conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
    conn.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(database), reader)
    )
    conn.execute(sql.SQL("REVOKE ALL ON SCHEMA public FROM PUBLIC"))
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA api TO {}").format(reader))
    conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA api TO {}").format(reader))
