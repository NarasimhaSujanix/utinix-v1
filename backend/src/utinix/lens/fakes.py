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
from dataclasses import dataclass

from utinix.lens.internal.model import DocumentMeta
from utinix.lens.ports import AuditEntry, Embedding, IngestionJob, JobState, StoredChunk

_DENSE_DIMENSIONS = 8

# Deliberately small but real: the shapes this corpus actually carries. The production
# masker is Shield's, which is far broader. Order matters - the grouped form is tried
# before the bare 12-digit run so a spaced Aadhaar is redacted as one hit, not two.
_IDENTIFIER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{4}[- ]\d{4}[- ]\d{4}\b"),
    re.compile(r"\b\d{12}\b"),
    re.compile(r"\b[6-9]\d{9}\b"),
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
        self._seen: set[tuple[str, str]] = set()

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
        self._seen.add((collection_id, content_sha256))

    async def has_content(self, *, collection_id: str, content_sha256: str) -> bool:
        return (collection_id, content_sha256) in self._seen

    def stored_chunks(self) -> tuple[StoredChunk, ...]:
        return tuple(chunk for write in self.writes for chunk in write.chunks)


class FakeJobStore:
    """Job state with the claim semantics a Postgres-backed queue would give."""

    def __init__(self) -> None:
        self._jobs: dict[str, IngestionJob] = {}
        self._keys: dict[str, str] = {}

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
        for job_id, job in self._jobs.items():
            if job.state is JobState.PENDING:
                claimed = IngestionJob(
                    job_id=job.job_id,
                    collection_id=job.collection_id,
                    object_ref=job.object_ref,
                    doc_family_id=job.doc_family_id,
                    state=JobState.RUNNING,
                    chunk_count=job.chunk_count,
                    failure=job.failure,
                    filename=job.filename,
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
