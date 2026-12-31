"""The Lens file flow's worker step: read one chat file into Vault (``UTINIX_FILE_FLOW=lens``).

Runs inside the Lens worker, ahead of a knowledge job, because a person is waiting in the
chat. It runs as ``utinix_worker``: it claims a file through Vault's functions, reads the bytes
(only clean ones: the object store refuses a blocked or unscanned file), runs Shield's file
scan on them (ClamAV passes macros and PDF JavaScript; Shield refuses them, #594), has Lens
read them on the Chat lane (masked, chunked, embedded; 60 s, 50 pages) and stores the chunks.
It never sees the file's name or owner (I-6), and logs codes only (I-1).

Outcomes, also counted in Pulse (``utinix_chat_files``):
    ready        chunks stored; the next answer in that chat may quote them
    failed       Lens refused the file (a typed reason, shown to the user)
    quarantined  ClamAV or Shield's file scan blocked it, or the scan could not finish
    released     a service was down; the file waits for the next try. After
                 ``MAX_RELEASES`` tries in a row it fails as ``dependency_unavailable``
                 instead of being retried for ever (Lens review of #575)
Owner: Vault (Indra).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from utinix.lens.api import (
    AttachmentDeps,
    AttachmentUnavailable,
    IngestionError,
    read_attachment,
)
from utinix.pulse import METRICS
from utinix.shield.api import scan_upload
from utinix.vault.ports import (
    ATTACHMENT_MIME,
    MAX_CHAT_FILE_CHUNKS,
    AttachmentRepository,
    ChatFileChunk,
    ChatFileStore,
    ClaimedChatFile,
    ObjectStore,
    ScanPending,
)

_log = logging.getLogger("utinix.vault.chat_files")

STALE_AFTER: Final = timedelta(minutes=10)  # a claim older than this is a dead worker's
MAX_RELEASES: Final = 5  # tries in a row while a service is down, then the file fails
Outcome = Literal["ready", "failed", "quarantined", "released"]


@dataclass(frozen=True, slots=True)
class ChatFileReader:
    """What one worker needs to read chat files. All ports; the worker builds the real ones."""

    files: ChatFileStore
    attachments: AttachmentRepository
    objects: ObjectStore
    lens: AttachmentDeps
    worker: str
    store: Literal["seaweedfs", "local"] = "local"
    # Releases in a row per file, in this worker only: enough to stop an endless retry.
    releases: dict[UUID, int] = field(default_factory=dict[UUID, int])


async def read_next_chat_file(reader: ChatFileReader) -> Outcome | None:
    """Claim and read the oldest waiting chat file. None when there is none."""
    claimed = await reader.files.claim_next(reader.worker)
    if claimed is None:
        return None
    started = time.perf_counter()
    outcome = await _read(reader, claimed)
    if outcome == "released":
        outcome = await _give_up_if_stuck(reader, claimed.attachment_id)
    else:
        reader.releases.pop(claimed.attachment_id, None)
    seconds = time.perf_counter() - started
    ready_after = (
        (datetime.now(UTC) - claimed.created_at).total_seconds() if outcome == "ready" else None
    )
    METRICS.chat_file(outcome, seconds, ready_after)
    _log.info("vault.chat_file.read", extra={"utinix.outcome": outcome})
    return outcome


async def _give_up_if_stuck(reader: ChatFileReader, file_id: UUID) -> Outcome:
    """Count a release; after `MAX_RELEASES` in a row, claim the file once more and fail it."""
    tries = reader.releases.get(file_id, 0) + 1
    if tries < MAX_RELEASES:
        reader.releases[file_id] = tries
        return "released"
    reader.releases.pop(file_id, None)
    again = await reader.files.claim_next(reader.worker)
    if again is None or again.attachment_id != file_id:
        if again is not None:  # another file came first: give it back untouched
            await reader.files.release(reader.worker, again.attachment_id)
        return "released"
    await reader.attachments.mark_failed(
        reader.worker, file_id, error_code="dependency_unavailable"
    )
    return "failed"


async def _read(reader: ChatFileReader, claimed: ClaimedChatFile) -> Outcome:  # noqa: PLR0911 - one return per outcome
    file_id, obj = claimed.attachment_id, claimed.object_id
    fetching = time.perf_counter()
    try:
        payload = await reader.objects.get(obj)
    except PermissionError:  # the scanner blocked it
        await reader.attachments.mark_quarantined(
            reader.worker, file_id, error_code="blocked_by_scan"
        )
        return "quarantined"
    except LookupError:
        await reader.attachments.mark_failed(reader.worker, file_id, error_code="file_missing")
        return "failed"
    except ValueError:  # the bytes do not match their recorded sha256: never read them
        await reader.attachments.mark_failed(reader.worker, file_id, error_code="file_corrupt")
        return "failed"
    except (ScanPending, ConnectionError):  # ScanPending is a ConnectionError: try later
        await reader.files.release(reader.worker, file_id)
        return "released"
    METRICS.store_op(reader.store, "get", time.perf_counter() - fetching)
    if not await _shield_passes(payload, claimed):
        await reader.attachments.mark_quarantined(
            reader.worker, file_id, error_code="blocked_by_scan"
        )
        return "quarantined"
    try:
        # The file's real name stays with the API; Lens gets the kind as a type hint only.
        read = await read_attachment(reader.lens, payload, filename=f"file.{claimed.kind}")
    except AttachmentUnavailable:
        await reader.files.release(reader.worker, file_id)
        return "released"
    except IngestionError as error:
        await reader.attachments.mark_failed(reader.worker, file_id, error_code=error.reason.value)
        return "failed"
    if read.flagged_count:  # the owner is not told yet: the log at least has the count
        _log.warning(
            "vault.chat_file.passages_left_out", extra={"utinix.items": read.flagged_count}
        )
    chunks = [
        ChatFileChunk(
            ordinal=c.ordinal,
            content=c.text,
            breadcrumb=c.breadcrumb,
            page=c.page,
            embedding=c.embedding.dense,
        )
        for c in read.chunks
    ]
    if len(chunks) > MAX_CHAT_FILE_CHUNKS:  # no retry can make it fit (Lens review of #575)
        await reader.attachments.mark_failed(reader.worker, file_id, error_code="too_large")
        return "failed"
    try:
        stored = await reader.files.store_chunks(reader.worker, file_id, chunks)
    except ValueError:  # Vault refused a chunk: a bug, but the file must still end
        await reader.attachments.mark_failed(reader.worker, file_id, error_code="chunk_invalid")
        return "failed"
    if not stored:
        return "released"  # the claim was reaped or the file deleted meanwhile
    if not await reader.attachments.mark_ready(reader.worker, file_id, chunk_count=len(chunks)):
        return "released"
    return "ready"


async def _shield_passes(payload: bytes, claimed: ClaimedChatFile) -> bool:
    """Shield's file scan; ``False`` means quarantine the file unread.

    ClamAV, at the store, finds known malware. Shield refuses what we never read whatever
    ClamAV says: DOCX macros, PDF JavaScript, embedded or encrypted files (#594). A scan that
    cannot finish fails closed: the file is not read, and it is quarantined rather than left
    claimed, reaped and retried for ever (#644 review). Logs carry codes only (I-1).
    """
    try:
        verdict = await scan_upload(payload, ATTACHMENT_MIME[claimed.kind])
    except Exception as error:  # noqa: BLE001 - converted to a quarantine, see the docstring
        # The type only: a parser's message can quote the file's own entry names (I-1).
        _log.error("vault.chat_file.scan_error", extra={"error.type": type(error).__name__})
        return False
    if verdict.blocked():
        _log.warning("vault.chat_file.refused", extra={"utinix.reason": verdict.reason})
        return False
    return True


async def reap_chat_files(reader: ChatFileReader) -> int:
    """Give dead workers' claims back to the queue."""
    reaped = await reader.files.reap(STALE_AFTER)
    if reaped:
        _log.warning("vault.chat_file.reaped", extra={"utinix.items": reaped})
    return reaped
