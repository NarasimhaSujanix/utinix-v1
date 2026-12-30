"""Start-up for the scan worker: ClamAV verdicts for new uploads.

Every upload waits in quarantine (`scan_status = 'pending'`) until this worker has had ClamAV
look at it; only then can anyone download it (ADR 0014).

The same process empties the trash of Utinix Files once an hour: entries trashed more than 30
days ago go, and so do stored files that no entry uses any more. It runs with `UTINIX_FILES` off
too, so switching the feature off does not keep people's deleted files.

P0: one organisation per worker (the dev org), like the Lens worker.

Environment:
    UTINIX_WORKER_DATABASE_URL  a login in ``utinix_worker``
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
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from utinix import __version__
from utinix.pulse import PulseSettings, configure
from utinix.vault import api as vault
from utinix.vault.ports import FileSpace, ScannerStore, ScannerUnavailableError, VirusScanner
from utinix_server.lens_worker import default_object_root

_log = logging.getLogger("utinix.vault.scan_worker")

IDLE_SECONDS: Final = 3.0
OUTAGE_BACKOFF_SECONDS: Final = 15.0
PURGE_SECONDS: Final = 3600.0
PURGE_BATCH: Final = 100


async def _pause(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


async def work(store: ScannerStore, scanner: VirusScanner, stop: asyncio.Event) -> None:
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


async def purge(files: FileSpace, stop: asyncio.Event) -> None:
    """Empty old trash now and then every `PURGE_SECONDS`, a batch at a time."""
    while not stop.is_set():
        purged = 0
        try:
            while not stop.is_set():
                batch = await files.purge_trash(datetime.now(UTC), PURGE_BATCH)
                purged += batch
                if batch < PURGE_BATCH:
                    break
        except Exception as error:  # noqa: BLE001 - logged, and tried again at the next run
            _log.error("vault.files.purge_error", extra={"error.type": type(error).__name__})
        if purged:
            _log.info("vault.files.purged", extra={"utinix.count": purged})
        await _pause(stop, PURGE_SECONDS)


async def run(env: Mapping[str, str]) -> None:
    database_url = env.get("UTINIX_WORKER_DATABASE_URL", "")
    org = env.get("UTINIX_DEV_ORG_ID", "")
    if not database_url or not org:
        raise SystemExit("set UTINIX_WORKER_DATABASE_URL and UTINIX_DEV_ORG_ID")
    org_id = UUID(org)
    engine = vault.create_engine(database_url)
    root = default_object_root(env)
    store = vault.create_scanner_store_from_env(engine, org_id, env, root)
    scanner = vault.create_clamd_scanner(
        env.get("UTINIX_CLAMD_HOST", "127.0.0.1"), int(env.get("UTINIX_CLAMD_PORT", "3310"))
    )
    files = vault.create_file_space(
        engine, org_id, vault.create_object_store_from_env(engine, org_id, env, root)
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):  # Windows has no loop signal handlers
            loop.add_signal_handler(signum, stop.set)
    _log.info("vault.scan_worker.started")
    try:
        await asyncio.gather(work(store, scanner, stop), purge(files, stop))
    finally:
        await engine.dispose()
        _log.info("vault.scan_worker.stopped")


def main() -> None:
    configure(PulseSettings.from_env("utinix-scan-worker", __version__))
    asyncio.run(run(os.environ))
