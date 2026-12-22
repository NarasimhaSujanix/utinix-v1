"""In-memory fakes with production semantics, one per port.

These are not mocks. A mock asserts that a call happened; these behave the way the real
adapter behaves, so a test that passes against them is evidence about the pipeline rather
than about the test's own wiring. Where a real adapter would reject something, the fake
rejects it too: `FakeJobStore.claim_pending` hands each job out exactly once, and
`FakeChunkStore.has_content` scopes deduplication per collection.

They are shipped in the package, not in `tests/`, because other layers will build against
Lens before the real adapters exist.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from utinix.lens.internal.model import DocumentMeta
from utinix.lens.ports import (
    MAX_ATTEMPTS,
    AuditEntry,
    Embedding,
    IngestionJob,
    JobState,
    StoredChunk,
)

_DENSE_DIMENSIONS = 8

# Deliberately small but real: the shapes this corpus actually carries. The production
# masker is Shield's, which is far broader. Order matters - the grouped form is tried
# before the bare 12-digit run so a spaced Aadhaar is redacted as one hit, not two.
_IDENTIFIER_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Digit lookarounds rather than \b: `Aadhaar123456789012` and `Mob9876543210` have no word
    # boundary before the digits, and a masker that needs one is bypassed by a label.
    re.compile(r"(?<!\d)\d{4}[ .\-]+\d{4}[ .\-]+\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{12}(?!\d)"),
    re.compile(r"(?<!\d)\d{2}-\d{10}(?!\d)"),
    re.compile(r"(?<!\d)(?:\+91[ \-]?|0)?[6-9]\d{4}[ \-]?\d{5}(?!\d)"),
)
REDACTION = "[REDACTED]"


class FakeObjectStore:
    """Serves bytes by object ref, and raises for an unknown one, as a real store does."""

    def __init__(self, objects: Mapping[str, bytes] | None = None) -> None:
        self._objects: dict[str, bytes] = dict(objects or {})

    def put(self, object_ref: str, payload: bytes) -> None:
        self._objects[object_ref] = payload

    async def fetch(self, object_ref: str) -> bytes:
        return self._objects[object_ref]


class FakeMask:
    """Redacts the identifier shapes this corpus carries, and counts the redactions.

    There is no inverse method, and there must never be one (invariant I-6).
    """

    async def mask(self, text: str) -> tuple[str, int]:
        redactions = 0
        masked = text
        for pattern in _IDENTIFIER_PATTERNS:
            masked, hits = pattern.subn(REDACTION, masked)
            redactions += hits
        return masked, redactions


class FakeEmbedder:
    """Deterministic vectors derived from the text itself.

    Uses sha256 rather than `hash()`, whose string seed is randomized per process: a fake
    that returned different vectors on different runs would make flaky tests look like
    retrieval bugs.
    """

    def __init__(self, dimensions: int = _DENSE_DIMENSIONS) -> None:
        self._dimensions = dimensions

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        return tuple(self._one(text) for text in texts)

    def _one(self, text: str) -> Embedding:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        dense = tuple(digest[i] / 255.0 for i in range(self._dimensions))
        sparse = {digest[i] * 256 + digest[i + 1]: digest[i] / 255.0 for i in (0, 2, 4)}
        return Embedding(dense=dense, sparse=sparse)


@dataclass(frozen=True, slots=True)
class ChunkWrite:
    """One accepted `write` call, kept so tests can assert what reached the store."""

    collection_id: str
    doc_family_id: str
    meta: DocumentMeta
    chunks: tuple[StoredChunk, ...]
    content_sha256: str


class FakeChunkStore:
    """Keeps what was written so tests can assert what reached the store."""

    def __init__(self) -> None:
        self.writes: list[ChunkWrite] = []
        self._seen: set[tuple[str, str, str]] = set()

    async def write(
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
    ) -> None:
        self.writes.append(
            ChunkWrite(
                collection_id=collection_id,
                doc_family_id=doc_family_id,
                meta=meta,
                chunks=tuple(chunks),
                content_sha256=content_sha256,
            )
        )
        self._seen.add((collection_id, doc_family_id, content_sha256))

    async def has_content(
        self, *, collection_id: str, doc_family_id: str, content_sha256: str
    ) -> bool:
        # Keyed on the family as well as the content: the same bytes under a second family
        # are a genuinely new document for that family and must be stored, not deduplicated
        # away against a write that only ever happened under the first family.
        return (collection_id, doc_family_id, content_sha256) in self._seen

    def stored_chunks(self) -> tuple[StoredChunk, ...]:
        return tuple(chunk for write in self.writes for chunk in write.chunks)


def _is_claimable(job: IngestionJob) -> bool:
    """A job a worker may pick up now.

    A pending job always, and a retryable failure while its attempts are within the cap. The
    `attempts <= MAX_ATTEMPTS` bound (rather than `<`) lets the attempt that will tip it over
    run and quarantine it on failure, so a job cannot be stuck `FAILED` with no further claim.
    """
    if job.state is JobState.PENDING:
        return True
    return (
        job.state is JobState.FAILED
        and job.failure is not None
        and job.failure.retryable
        and job.attempts <= MAX_ATTEMPTS
    )


class FakeJobStore:
    """Job state with the claim semantics a Postgres-backed queue would give."""

    def __init__(self) -> None:
        self._jobs: dict[str, IngestionJob] = {}
        self._keys: dict[str, str] = {}
        # Test hook: job ids this store reports as no longer held (claim lost).
        self.lost: set[str] = set()

    async def still_held(self, job: IngestionJob) -> bool:
        return job.job_id not in self.lost

    async def create(self, job: IngestionJob, *, idempotency_key: str) -> IngestionJob:
        existing = self._keys.get(idempotency_key)
        if existing is not None:
            return self._jobs[existing]
        self._jobs[job.job_id] = job
        self._keys[idempotency_key] = job.job_id
        return job

    async def get(self, job_id: str) -> IngestionJob | None:
        return self._jobs.get(job_id)

    async def find_by_key(self, idempotency_key: str) -> IngestionJob | None:
        job_id = self._keys.get(idempotency_key)
        return None if job_id is None else self._jobs[job_id]

    async def update(self, job: IngestionJob) -> None:
        self._jobs[job.job_id] = job

    async def claim_pending(self) -> IngestionJob | None:
        """Hand out the next runnable job: a pending one, or a retryable failure under its cap.

        Built with `dataclasses.replace` so every field - the effective dates, the request
        fingerprint, the attempt count - carries through untouched; rebuilding the job field
        by field silently dropped whichever field was added most recently. Re-claiming a
        retryable `FAILED` job (not a `QUARANTINED` one, which is terminal) is what gives the
        transient/terminal split any operational effect: without it one embedding outage would
        leave a document `FAILED` forever, in a state `list_quarantined` does not show.
        """
        for job_id, job in self._jobs.items():
            if _is_claimable(job):
                claimed = replace(
                    job, state=JobState.RUNNING, attempts=job.attempts + 1, failure=None
                )
                self._jobs[job_id] = claimed
                return claimed
        return None

    async def list_quarantined(self, *, limit: int) -> tuple[IngestionJob, ...]:
        quarantined = [job for job in self._jobs.values() if job.state is JobState.QUARANTINED]
        return tuple(quarantined[:limit])


class FakeAudit:
    """Collects audit events so tests can assert counts were recorded and text was not."""

    def __init__(self) -> None:
        self.events: list[AuditEntry] = []

    async def record(self, entry: AuditEntry) -> None:
        self.events.append(entry)
