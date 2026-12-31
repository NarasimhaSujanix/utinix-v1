"""Start-up for the audit relay: admin decisions from `ops.outbox` into the audit trail (I-11).

A process of its own: it holds the audit writer's login and the key behind the staff hashes, and
the workers that open untrusted files must hold neither. A second one is safe, rows are claimed.

Environment:
    UTINIX_WORKER_DATABASE_URL  a login in ``utinix_worker`` on the main database
    UTINIX_AUDIT_DATABASE_URL   a login in ``utinix_audit_writer`` on ``utinix_audit``
    UTINIX_HMAC_KEY_FILE        the API's key file, so a person has one hash in every row
    UTINIX_METRICS_PORT         19469, the port Prometheus reads

Owner: Pulse (Indra).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import logging
import os
import signal
from collections.abc import Callable, Mapping
from typing import Final

from utinix import __version__
from utinix.pulse import METRICS, PulseSettings, configure
from utinix.vault import api as vault
from utinix.vault.ports import AuditOutbox, AuditRepository
from utinix_server.main import load_hmac_key

_log = logging.getLogger("utinix.audit.relay")

IDLE_SECONDS: Final = 5.0
BACKOFF_SECONDS: Final = (5.0, 15.0, 30.0, 60.0)
BATCH: Final = 200  # rows between two looks at the queue


def actor_hasher(key: bytes) -> Callable[[str], str]:
    """The same hash as ``ApiServices.actor_hmac_for``; a unit test holds the two together."""

    def actor_hmac(user_id: str) -> str:
        digest = hmac.new(key, user_id.encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    return actor_hmac


async def _pause(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


async def drain(outbox: AuditOutbox, audit: AuditRepository, stop: asyncio.Event) -> bool:
    """Deliver up to ``BATCH`` rows; True when nothing is due any more."""
    for _ in range(BATCH):
        if stop.is_set():
            return True
        recorded = await outbox.deliver_one(audit)
        if recorded is None:
            return True
        METRICS.audit_outbox_row(recorded=recorded)
        if not recorded:
            _log.error("audit.relay.refused")
    return False


async def work(outbox: AuditOutbox, audit: AuditRepository, stop: asyncio.Event) -> None:
    failures = 0
    while not stop.is_set():
        try:
            try:
                empty = await drain(outbox, audit, stop)
            finally:  # with the audit database down, the age of what waits must still go up
                state = await outbox.state()
                METRICS.audit_outbox_state(state.waiting, state.oldest_seconds)
        except Exception as error:  # noqa: BLE001 - logged and retried; the rows stay queued
            # The type only: a database error's message can carry statement parameters (I-1).
            _log.warning("audit.relay.unavailable", extra={"error.type": type(error).__name__})
            await _pause(stop, BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS) - 1)])
            failures += 1
            continue
        failures = 0
        if empty:
            await _pause(stop, IDLE_SECONDS)


async def run(env: Mapping[str, str]) -> None:
    worker_url = env.get("UTINIX_WORKER_DATABASE_URL", "").strip()
    audit_url = env.get("UTINIX_AUDIT_DATABASE_URL", "").strip()
    if not worker_url or not audit_url:
        raise SystemExit("set UTINIX_WORKER_DATABASE_URL and UTINIX_AUDIT_DATABASE_URL")
    hasher = actor_hasher(load_hmac_key(env))
    engine, audit_engine = vault.create_engine(worker_url), vault.create_engine(audit_url)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):  # Windows has no loop signal handlers
            loop.add_signal_handler(signum, stop.set)
    _log.info("audit.relay.started")
    try:
        await work(vault.create_audit_outbox(engine, hasher),
                   vault.create_audit_repository(audit_engine), stop)  # fmt: skip
    finally:
        await engine.dispose()
        await audit_engine.dispose()
        _log.info("audit.relay.stopped")


def main() -> None:
    configure(PulseSettings.from_env("utinix-audit-relay", __version__))
    asyncio.run(run(os.environ))
