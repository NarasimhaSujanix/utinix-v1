"""Start-up hardening for the workers: where the database URL comes from, and who may read it.

The worker's database URL holds a password. Three leaks are closed here:

- **Argv and the child's environment.** The URL is never an argument. The sandbox child is
  spawned with an allowlisted environment already (`parser_sandbox.child_environment`).
- **The launcher's environment.** `uv run`, `make` and `bash -c` keep their own copy of a
  variable they were started with, readable by a same-user process. A URL in an owner-only
  file (`UTINIX_WORKER_DATABASE_URL_FILE`) is in no process environment at all. The plain
  variable still works for development: it is popped from this process's environment at once.
- **A same-user child reading the parent's memory.** On Linux the parent sets
  `PR_SET_DUMPABLE=0` before it spawns anything, so `/proc/<ppid>/environ` and `/mem` belong
  to root.

The URL is never echoed: every error here has a fixed message (libpq itself quotes a
malformed URL, password included, so the URL is checked before libpq sees it).

Owner: Bedrock (Lourdu Raju).
"""

from __future__ import annotations

import logging
import os
import sys
import urllib.parse
from collections.abc import MutableMapping
from pathlib import Path
from typing import Final

_log = logging.getLogger("utinix.worker.hardening")

DB_URL_ENV: Final = "UTINIX_WORKER_DATABASE_URL"
DB_URL_FILE_ENV: Final = "UTINIX_WORKER_DATABASE_URL_FILE"
EXIT_CONFIG: Final = 2  # a start-up configuration error, never a retryable outage
_PR_SET_DUMPABLE: Final = 4
_MAX_PORT: Final = 65535
_DEL: Final = 0x7F
_SPACE: Final = 0x20
_hardened = False


class DatabaseConfigError(ValueError):
    """The database URL is missing or unusable. The message never holds the URL or a part of it."""


def validate_db_url(url: str) -> str:
    """A postgres URL, checked before libpq sees it. Raises `DatabaseConfigError`."""
    bad = DatabaseConfigError(
        "database URL is invalid; expected postgresql://user:password@host:port/dbname"
    )
    url = url.strip()
    # A NUL or any control character is no part of a URL: libpq would cut or reject it, and the
    # failure would read as "database down" instead of a configuration error.
    if any(ord(ch) < _SPACE or ord(ch) == _DEL for ch in url):
        raise bad
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port  # parsed lazily: a bad port raises here
    except ValueError:
        raise bad from None
    query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
    # An empty `?host=` overrides the URL's host with libpq's default (a local socket): the
    # worker would silently use another server than the URL names.
    if any(not value.strip() for value in query.get("host", [])):
        raise bad
    host = parts.hostname or query.get("host")
    if parts.scheme not in ("postgresql", "postgres") or not host or not parts.path.strip("/"):
        raise bad
    if port is not None and not 0 < port <= _MAX_PORT:
        raise bad
    return url


def read_db_url_file(path: str) -> str:
    """The URL from a file. On POSIX the file must be owner-only (no group or other bits);
    Windows has no such mode bits, so there the file's ACL is the operator's to set."""
    target = Path(path)
    if os.name == "posix" and target.stat().st_mode & 0o077:
        raise PermissionError("database URL file must be owner-only (chmod 600)")
    lines = target.read_text(encoding="utf-8").strip().splitlines()
    if not lines or not lines[0].strip():
        raise DatabaseConfigError("database URL file is empty")
    return lines[0].strip()


def resolve_database_url(env: MutableMapping[str, str]) -> str:
    """The worker's database URL: from the owner-only file when `…_URL_FILE` is set, else from
    the plain variable. The plain variable is removed from `env` either way. A file that was
    asked for and cannot be used is an error; there is no fallback to the variable."""
    from_env = env.pop(DB_URL_ENV, "")
    path = env.get(DB_URL_FILE_ENV)
    if path is not None:  # set but empty is a mistake, not "unset": fail closed
        if not path.strip():
            raise DatabaseConfigError(f"{DB_URL_FILE_ENV} is set but empty")
        try:
            url = read_db_url_file(path)
        except OSError:
            raise DatabaseConfigError(
                "database URL file refused: an owner-only file (chmod 600) holding one URL "
                "is needed"
            ) from None
        except UnicodeDecodeError:
            raise DatabaseConfigError("database URL file is not UTF-8 text") from None
    elif from_env:
        _log.warning("worker.db_url_from_environment", extra={"utinix.outcome": "use_url_file"})
        url = from_env
    else:
        raise DatabaseConfigError(f"set {DB_URL_FILE_ENV} (or {DB_URL_ENV} for development)")
    return validate_db_url(url)


def database_url_or_exit(env: MutableMapping[str, str]) -> str:
    """`resolve_database_url`, but a configuration error ends the process with exit 2."""
    try:
        return resolve_database_url(env)
    except DatabaseConfigError as error:
        _log.error("worker.database_config", extra={"error.type": type(error).__name__})
        raise SystemExit(EXIT_CONFIG) from None


def harden_parent() -> None:
    """Linux: make this process non-dumpable before the first spawn, once. Elsewhere a no-op.

    Residual risk, as documented for the hybrid: a launcher that is not an exec keeps its own
    initial environment; a child still has the network and the user's files."""
    global _hardened  # noqa: PLW0603 - once per process
    if _hardened or sys.platform != "linux":
        return
    import ctypes  # noqa: PLC0415 - Linux only

    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "could not make the process non-dumpable")
    _hardened = True
