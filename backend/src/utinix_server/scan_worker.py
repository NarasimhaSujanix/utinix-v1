"""Start-up for the scan worker: ClamAV verdicts for new uploads.

Every upload waits in quarantine (`scan_status = 'pending'`) until this worker has had ClamAV
look at it; only then can anyone download it (ADR 0014).

P0: one organisation per worker (the dev org), like the Lens worker.

Environment:
    UTINIX_WORKER_DATABASE_URL_FILE  an owner-only file (chmod 600) holding the URL of a
                                login in ``utinix_worker``: the URL is then in no environment
    UTINIX_WORKER_DATABASE_URL  the same URL as a variable (development); removed from the
                                environment at start-up. The file wins; see ``hardening``
    UTINIX_DEV_ORG_ID           the organisation whose uploads this worker scans
    UTINIX_CLAMD_HOST           clamd's address (default 127.0.0.1)
    UTINIX_CLAMD_PORT           clamd's TCP port (default 3310)
    UTINIX_S3_ENDPOINT, UTINIX_S3_ACCESS_KEY, UTINIX_S3_SECRET_KEY
                                the object store (SeaweedFS); without them, the local folder
    UTINIX_OBJECT_ROOT          the local folder (default ~/.local/share/utinix/objects)

Owner: Vault (Indra), wiring by Bedrock.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
from collections.abc import MutableMapping
from typing import Final
from uuid import UUID

from utinix import __version__
from utinix.pulse import PulseSettings, configure
from utinix.vault import api as vault
from utinix.vault.ports import ManagedObjectStore, ScannerUnavailableError, VirusScanner
from utinix_server.hardening import database_url_or_exit, harden_parent
from utinix_server.lens_worker import default_object_root

_log = logging.getLogger("utinix.vault.scan_worker")

IDLE_SECONDS: Final = 3.0
OUTAGE_BACKOFF_SECONDS: Final = 15.0


async def _pause(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


async def work(store: ManagedObjectStore, scanner: VirusScanner, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            clean, blocked = await vault.scan_uploads(store, scanner)
        except ScannerUnavailableError:
            _log.warning("vault.scan.scanner_unavailable")
            await _pause(stop, OUTAGE_BACKOFF_SECONDS)
            continue
        except Exception as error:  # noqa: BLE001 - logged and retried
            # The type only: a database error's message can carry statement parameters (I-1).
            _log.error("vault.scan.error", extra={"error.type": type(error).__name__})
            await _pause(stop, OUTAGE_BACKOFF_SECONDS)
            continue
        if not clean and not blocked:
            await _pause(stop, IDLE_SECONDS)


async def run(env: MutableMapping[str, str]) -> None:
    org = env.get("UTINIX_DEV_ORG_ID", "")
    if not org:
        raise SystemExit("set UTINIX_DEV_ORG_ID")
    database_url = database_url_or_exit(env)  # exit 2 on a bad file or URL; never echoed
    org_id = UUID(org)
    engine = vault.create_engine(database_url)
    root = default_object_root(env)
    store = vault.create_object_store_from_env(engine, org_id, env, root, roles=("scanner",))
    scanner = vault.create_clamd_scanner(
        env.get("UTINIX_CLAMD_HOST", "127.0.0.1"), int(env.get("UTINIX_CLAMD_PORT", "3310"))
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):  # Windows has no loop signal handlers
            loop.add_signal_handler(signum, stop.set)
    _log.info("vault.scan_worker.started")
    try:
        await work(store, scanner, stop)
    finally:
        await engine.dispose()
        _log.info("vault.scan_worker.stopped")


def main() -> None:
    harden_parent()
    configure(PulseSettings.from_env("utinix-scan-worker", __version__))
    asyncio.run(run(os.environ))
