"""Small shared pieces for the console modules: paths, time, a cache and a subprocess helper.

Nothing here knows about layers, services or HTTP. `console.py` runs as a script, so the other
console modules import from here and never from `console` (that would load the script twice).
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[1]
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def iso(epoch_s: float) -> str:
    """Seconds since the epoch as ISO 8601 in IST."""
    return datetime.fromtimestamp(epoch_s, IST).isoformat(timespec="seconds")


def run(argv: Sequence[str], *, timeout: float = 5.0, cwd: Path | None = None) -> str | None:
    """Standard output of a fixed command, or None if it is missing, fails or overstays.

    Only for commands whose arguments this code builds itself (git, docker, ss, nvidia-smi):
    there is no shell, and nothing from a request ever reaches `argv` unchecked.
    """
    try:
        done = subprocess.run(  # noqa: S603 - argv is built by the caller from fixed values
            list(argv),
            cwd=cwd or ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def run_lenient(argv: Sequence[str], *, timeout: float = 5.0) -> str:
    """Like `run`, but keeps the output of a command that exits non-zero ("" if it cannot run).

    `docker inspect a b c` prints what it finds and exits 1 when one name is missing.
    """
    try:
        done = subprocess.run(  # noqa: S603 - argv is built by the caller from fixed values
            list(argv),
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout


class Cached[T]:
    """A value recomputed at most every `ttl` seconds.

    The first caller computes it. After that, with `stale_ok`, a stale value is returned at once
    while one background thread refreshes it, so a 5-second poll never waits for git or a file
    walk. Without `stale_ok` a stale value is recomputed by the caller (one caller at a time),
    for things that must be current, such as which services are up.
    """

    def __init__(self, ttl: float, compute: Callable[[], T], *, stale_ok: bool = True) -> None:
        self._ttl = ttl
        self._compute = compute
        self._stale_ok = stale_ok
        self._lock = threading.Lock()
        self._first = threading.Lock()
        self._value: T | None = None
        self._has = False
        self._at = 0.0
        self._refreshing = False

    def _fresh(self) -> bool:
        return self._has and time.monotonic() - self._at < self._ttl

    def get(self) -> T:
        with self._lock:
            if self._fresh():
                return cast(T, self._value)  # _has guards it; T itself may be None
            if self._has and self._stale_ok:
                if not self._refreshing:
                    self._refreshing = True
                    threading.Thread(target=self._refresh, daemon=True).start()
                return cast(T, self._value)
        with self._first:
            with self._lock:
                if self._fresh():
                    return cast(T, self._value)
            value = self._compute()
            self._store(value)
            return value

    def invalidate(self) -> None:
        with self._lock:
            self._at = 0.0

    def _store(self, value: T) -> None:
        with self._lock:
            self._value, self._has, self._at = value, True, time.monotonic()

    def _refresh(self) -> None:
        try:
            self._store(self._compute())
        finally:
            with self._lock:
                self._refreshing = False
