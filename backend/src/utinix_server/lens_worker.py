"""Start-up for the Lens worker: claims ingestion jobs from Vault's queue and runs them.

Like ``main``, it sits outside the ``utinix`` package so it may build the real Vault engine and
the Cortex client, then hands them to Lens through ports (``utinix.api.lens_adapters``).

P0: one organisation per worker (the dev org), objects on a local folder, masking by Shield's
document view. Several workers may run: the queue's claim skips locked jobs.

Environment:
    UTINIX_WORKER_DATABASE_URL  a login in ``utinix_worker``
    UTINIX_DEV_ORG_ID           the organisation whose queue this worker serves
    UTINIX_OBJECT_ROOT          the object store's folder (default ~/.local/share/utinix/objects)
    UTINIX_DEV_SOURCES          dev manifest of titles for citations (optional)
    UTINIX_LENS_DOCLING         ``on`` or ``off`` (default): parse PDF, DOCX and PPTX with
                                Docling in a sandboxed child (``parser_registry``)
    UTINIX_DOCLING_ARTIFACTS    Docling's model weights folder; required when that flag is on
    UTINIX_LENS_OCR             ``on`` or ``off`` (default): read scanned pages with the OCR
                                service at UTINIX_OCR_URL (``parser_registry`` lists the rest)
    UTINIX_FILE_FLOW            ``lens``: also read files attached to chats, ahead of each
                                knowledge job (``chat_file_reader``); ``normal`` (default): no
    UTINIX_OBJECT_STORE         ``seaweedfs`` or ``local``; the same value as the API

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
import contextlib
import logging
import os
import signal
import socket
import time
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Final
from uuid import UUID

from utinix import __version__
from utinix.api.lens_adapters import CortexOcr, build_attachment_deps, build_worker_deps
from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.cortex.ocr import HttpOcrReader
from utinix.lens.api import IngestionDeps, WorkerMustStop, run_pending_job
from utinix.pulse import PulseSettings, configure
from utinix.vault import api as vault
from utinix.vault.ports import DatabaseConfigError, IngestionQueue
from utinix_server.chat_file_reader import (
    ChatFileReader,
    read_next_chat_file,
    reap_chat_files,
)
from utinix_server.flows import announce
from utinix_server.parser_registry import ocr_service_url, worker_ocr, worker_parsers
from utinix_server.parser_sandbox import SandboxLimits

_log = logging.getLogger("utinix.lens.worker")

REPO: Final = Path(__file__).resolve().parents[3]
IDLE_SECONDS: Final = 2.0
ERROR_BACKOFF_SECONDS: Final = 10.0
REAP_EVERY_SECONDS: Final = 60.0
STALE_AFTER: Final = timedelta(minutes=5)  # heartbeats come every 30 s
# What a job needs besides the parse: fetch, mask, embed, store.
STAGE_MARGIN_SECONDS: Final = 60.0
# What each extractor that fails fast (a crash, a typed refusal) costs before the next one runs.
QUICK_FAILURE_SECONDS: Final = 10.0


def check_job_deadline(
    limits: SandboxLimits, job_deadline_seconds: float, chain_length: int = 1
) -> None:
    """Refuse limits under which one extractor chain can outlast the job (see the docstring).

    A timeout or memory cap ends the chain, so the worst case is one full parse plus a quick
    failure for each of the other `chain_length - 1` extractors tried before it.
    """
    worst = limits.worst_case_seconds + (chain_length - 1) * QUICK_FAILURE_SECONDS
    if worst + STAGE_MARGIN_SECONDS >= job_deadline_seconds:
        raise ValueError(
            "sandbox init_seconds + cap_seconds + grace + quick failures of the extractor chain"
            " + stage margin must be less than the job deadline"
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


async def work(
    deps: IngestionDeps,
    queue: IngestionQueue,
    stop: asyncio.Event,
    chat_files: ChatFileReader | None = None,
) -> None:
    """Run jobs until `stop` is set. A job in flight finishes first; Lens never raises for a
    bad document, so an error here is the queue or the database itself. With `chat_files`
    (the Lens file flow), one waiting chat file is read before each job: a person is waiting
    for it, and alternating keeps either queue from starving the other."""
    last_reap = 0.0
    while not stop.is_set():
        read: str | None = None
        try:
            if time.monotonic() - last_reap > REAP_EVERY_SECONDS:
                if reaped := await queue.reap(STALE_AFTER):
                    _log.warning("lens.worker.reaped", extra={"utinix.items": reaped})
                if chat_files is not None:
                    await reap_chat_files(chat_files)
                last_reap = time.monotonic()
            if chat_files is not None:
                read = await _chat_step(chat_files)
            job = await run_pending_job(deps)
        except (WorkerMustStop, DatabaseConfigError) as error:
            # No retry fixes a refused login, and a document must not pay for it (#442): stop
            # the process so the supervisor shows it failed. The message is the kind only.
            _log.critical("lens.worker.config_error", extra={"error.type": type(error).__name__})
            raise
        except Exception as error:  # noqa: BLE001 - logged and retried, see below
            # The type only: a database error's message can carry statement parameters, which
            # here are chunk text (I-1). The loop backs off and tries again; the job, if one
            # was claimed, is reaped back to the queue when its heartbeat stops.
            _log.error("lens.worker.error", extra={"error.type": type(error).__name__})
            await _pause(stop, ERROR_BACKOFF_SECONDS)
            continue
        if job is None and read in {None, "released"}:
            # Nothing done, or a chat file waits on a service that is down: do not spin.
            await _pause(stop, IDLE_SECONDS)
        elif job is not None:
            _log.info(
                "lens.worker.job",
                extra={"utinix.outcome": job.state.value, "utinix.items": job.chunk_count},
            )


async def _chat_step(chat_files: ChatFileReader) -> str | None:
    """One chat file, never in the way of the knowledge job after it (Lens review of #575):
    an error here is logged by type and the loop goes on to the job."""
    try:
        return await read_next_chat_file(chat_files)
    except (WorkerMustStop, DatabaseConfigError):
        raise
    except Exception as error:  # noqa: BLE001 - logged; the knowledge job still runs
        _log.error("lens.worker.chat_file_error", extra={"error.type": type(error).__name__})
        return "released"


async def run(env: Mapping[str, str]) -> None:
    database_url = env.get("UTINIX_WORKER_DATABASE_URL", "")
    org = env.get("UTINIX_DEV_ORG_ID", "")
    if not database_url or not org:
        raise SystemExit("set UTINIX_WORKER_DATABASE_URL and UTINIX_DEV_ORG_ID")
    org_id = UUID(org)
    catalogue = env.get("UTINIX_CORTEX_CATALOGUE", str(REPO / "deploy/cortex/catalogue.yaml"))
    sources = env.get("UTINIX_DEV_SOURCES")
    flow, store = announce(env)  # UTINIX_FILE_FLOW, UTINIX_OBJECT_STORE: as the API's
    parsers = worker_parsers(env)  # a bad flag stops start-up here, before any connection
    ocr_url = ocr_service_url(env)
    reader = None if ocr_url is None else HttpOcrReader(ocr_url)
    ocr = None if reader is None else worker_ocr(env, CortexOcr(reader))

    engine = vault.create_engine(database_url)
    cortex = VLLMCortex(load_catalogue(catalogue))
    queue = vault.create_ingestion_queue(engine, org_id)
    objects = vault.create_object_store_from_env(engine, org_id, env, default_object_root(env))
    worker = f"lens-{socket.gethostname()}-{os.getpid()}"
    deps = build_worker_deps(
        org_id=org_id,
        worker=worker,
        queue=queue,
        intake=vault.create_knowledge_intake(engine, org_id),
        chunks=vault.create_chunk_repository(engine),
        objects=objects,
        embedder=cortex,
        manifest=Path(sources) if sources else None,
        registry=parsers.registry,
        ocr=None if ocr is None else ocr.deps,
        # A document whose table numbers two readers disagree on is kept as a draft for a
        # knowledge owner to accept or reject, and is not refused outright (ADR 0032).
        held=vault.create_held_versions(engine),
        readings=vault.create_reading_store(engine, org_id),
    )
    chat_files = (
        ChatFileReader(
            files=vault.create_chat_file_store(engine, org_id),
            attachments=vault.create_attachment_repository(engine),
            objects=objects,
            # A user's file goes to the sandboxed parsers, as a knowledge document does.
            lens=build_attachment_deps(
                embedder=cortex,
                registry=parsers.registry,
                ocr=None if ocr is None else ocr.deps,
            ),
            worker=worker,
            store=store,
        )
        if flow == "lens"
        else None
    )
    try:
        longest_chain = max(
            (len(parsers.registry.resolve(t)) for t in parsers.registry.supported_types()),
            default=1,
        )
        check_job_deadline(parsers.limits, deps.job_deadline_seconds, longest_chain)  # pre-job
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGTERM, signal.SIGINT):
            # Windows has no loop signal handlers: there Ctrl+C arrives as KeyboardInterrupt
            # and the `finally` below still closes the parsers, the model client and the pool.
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(signum, stop.set)
        _log.info("lens.worker.started")
        if ocr is not None:
            _log.info("lens.worker.ocr_on")
        await work(deps, queue, stop, chat_files)
    finally:
        await asyncio.to_thread(parsers.close)  # blocks while a parse is in flight
        if ocr is not None:
            await asyncio.to_thread(ocr.close)
        if reader is not None:
            await reader.aclose()
        await cortex.aclose()
        await engine.dispose()
        _log.info("lens.worker.stopped")


def main() -> None:
    configure(PulseSettings.from_env("utinix-lens-worker", __version__))
    try:
        asyncio.run(run(os.environ))
    except (WorkerMustStop, DatabaseConfigError) as error:
        raise SystemExit(f"lens worker stopped: {error}") from error
