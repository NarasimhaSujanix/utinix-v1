"""Start-up for the Lens worker: claims ingestion jobs from Vault's queue and runs them.

Like ``main``, it sits outside the ``utinix`` package so it may build the real Vault engine and
the Cortex client, then hands them to Lens through ports (``utinix.api.lens_adapters``).

P0: one organisation per worker (the dev org), objects on a local folder, masking by Shield's
document view. Several workers may run: the queue's claim skips locked jobs.

Environment:
    UTINIX_WORKER_DATABASE_URL_FILE  an owner-only file (chmod 600) holding the URL of a
                                login in ``utinix_worker``: the URL is then in no environment
    UTINIX_WORKER_DATABASE_URL  the same URL as a variable (development); it is removed from
                                the environment at start-up, and the file wins when both are set
    UTINIX_DEV_ORG_ID           the organisation whose queue this worker serves
    UTINIX_OBJECT_ROOT          the object store's folder (default ~/.local/share/utinix/objects)
    UTINIX_DEV_SOURCES          dev manifest of titles for citations (optional)
    UTINIX_LENS_DOCLING         ``on`` or ``off`` (default): parse PDF, DOCX and PPTX with
                                Docling in a sandboxed child (``parser_registry``)
    UTINIX_DOCLING_ARTIFACTS    Docling's model weights folder; required when that flag is on

Stopping waits for a parse in flight: up to 780 s (the parse cap) plus 5 s per busy sandbox
slot, so the service manager's stop timeout must allow for that.

A parse must end, even at its worst, well inside the Lens job deadline: otherwise a slow
document always fails as ``job_deadline`` (retried in full) and never as ``parse_timeout``, and
the abandoned parse keeps the sandbox slot into the next job. `check_job_deadline` refuses to
start a worker whose limits break that.

Owner: Lens (Narasimha), wiring by Bedrock (Lourdu Raju).
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import time
from collections.abc import Mapping, MutableMapping
from datetime import timedelta
from pathlib import Path
from typing import Final
from uuid import UUID

from utinix import __version__
from utinix.api.lens_adapters import build_worker_deps
from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.lens.api import IngestionDeps, run_pending_job
from utinix.pulse import PulseSettings, configure
from utinix.vault import api as vault
from utinix.vault.ports import IngestionQueue
from utinix_server.hardening import database_url_or_exit, harden_parent
from utinix_server.parser_registry import worker_parsers
from utinix_server.parser_sandbox import SandboxLimits

_log = logging.getLogger("utinix.lens.worker")

REPO: Final = Path(__file__).resolve().parents[3]
IDLE_SECONDS: Final = 2.0
ERROR_BACKOFF_SECONDS: Final = 10.0
REAP_EVERY_SECONDS: Final = 60.0
STALE_AFTER: Final = timedelta(minutes=5)  # heartbeats come every 30 s
# What a job needs besides the parse: fetch, mask, embed, store.
STAGE_MARGIN_SECONDS: Final = 60.0


def check_job_deadline(limits: SandboxLimits, job_deadline_seconds: float) -> None:
    """Refuse limits under which a parse can outlast the job (see the module docstring)."""
    if limits.worst_case_seconds + STAGE_MARGIN_SECONDS >= job_deadline_seconds:
        raise ValueError(
            "sandbox init_seconds + cap_seconds + grace + stage margin must be less than the"
            " job deadline"
        )


def default_object_root(env: Mapping[str, str]) -> Path:
    data = env.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(env.get("UTINIX_OBJECT_ROOT", str(Path(data) / "utinix/objects")))


async def _pause(stop: asyncio.Event, seconds: float) -> None:
    """Sleep, but wake at once on shutdown."""
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        return


async def work(deps: IngestionDeps, queue: IngestionQueue, stop: asyncio.Event) -> None:
    """Run jobs until `stop` is set. A job in flight finishes first; Lens never raises for a
    bad document, so an error here is the queue or the database itself."""
    last_reap = 0.0
    while not stop.is_set():
        try:
            if time.monotonic() - last_reap > REAP_EVERY_SECONDS:
                if reaped := await queue.reap(STALE_AFTER):
                    _log.warning("lens.worker.reaped", extra={"utinix.items": reaped})
                last_reap = time.monotonic()
            job = await run_pending_job(deps)
        except Exception as error:  # noqa: BLE001 - logged and retried, see below
            # The type only: a database error's message can carry statement parameters, which
            # here are chunk text (I-1). The loop backs off and tries again; the job, if one
            # was claimed, is reaped back to the queue when its heartbeat stops.
            _log.error("lens.worker.error", extra={"error.type": type(error).__name__})
            await _pause(stop, ERROR_BACKOFF_SECONDS)
            continue
        if job is None:
            await _pause(stop, IDLE_SECONDS)
        else:
            _log.info(
                "lens.worker.job",
                extra={"utinix.outcome": job.state.value, "utinix.items": job.chunk_count},
            )


async def run(env: MutableMapping[str, str]) -> None:
    org = env.get("UTINIX_DEV_ORG_ID", "")
    if not org:
        raise SystemExit("set UTINIX_DEV_ORG_ID")
    database_url = database_url_or_exit(env)  # exit 2 on a bad file or URL; never echoed
    org_id = UUID(org)
    catalogue = env.get("UTINIX_CORTEX_CATALOGUE", str(REPO / "deploy/cortex/catalogue.yaml"))
    sources = env.get("UTINIX_DEV_SOURCES")
    parsers = worker_parsers(env)  # a bad flag stops start-up here, before any connection

    engine = vault.create_engine(database_url)
    cortex = VLLMCortex(load_catalogue(catalogue))
    queue = vault.create_ingestion_queue(engine, org_id)
    deps = build_worker_deps(
        org_id=org_id,
        worker=f"lens-{socket.gethostname()}-{os.getpid()}",
        queue=queue,
        intake=vault.create_knowledge_intake(engine, org_id),
        chunks=vault.create_chunk_repository(engine),
        objects=vault.create_object_store_from_env(engine, org_id, env, default_object_root(env)),
        embedder=cortex,
        manifest=Path(sources) if sources else None,
        registry=parsers.registry,
    )
    try:
        check_job_deadline(parsers.limits, deps.job_deadline_seconds)  # before any job runs
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(signum, stop.set)
        _log.info("lens.worker.started")
        await work(deps, queue, stop)
    finally:
        await asyncio.to_thread(parsers.close)  # blocks while a parse is in flight
        await cortex.aclose()
        await engine.dispose()
        _log.info("lens.worker.stopped")


def main() -> None:
    harden_parent()  # before the first child is spawned
    configure(PulseSettings.from_env("utinix-lens-worker", __version__))
    asyncio.run(run(os.environ))
