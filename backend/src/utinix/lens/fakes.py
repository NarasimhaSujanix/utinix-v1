"""In-memory fakes with production semantics, one per port.

These are not mocks. A mock asserts that a call happened; these behave the way the real
adapter behaves, so a test that passes against them is evidence about the pipeline rather
than about the test's own wiring. Where a real adapter would reject something, the fake
rejects it too: `FakeJobStore.claim_pending` hands each job out exactly once, and
`FakeChunkStore.compare` looks only at what the same family wrote.

They are shipped in the package, not in `tests/`, because other layers will build against
Lens before the real adapters exist.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import DocumentMeta, PageRoute
from utinix.lens.ports import (
    MAX_ATTEMPTS,
    MAX_PICTURES_PER_READ,
    AuditEntry,
    Embedding,
    HeldTable,
    IngestionJob,
    JobState,
    MaskBlock,
    OcrPage,
    OcrRegion,
    OcrUnavailable,
    PageImage,
    ReadReport,
    StoredChunk,
    StoredMatch,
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
_SEGMENT_TOKEN = re.compile(r"[\w/#.\-]+")
_YEAR = re.compile(r"(?:19|20)\d{2}(?:-\d{2,4})?")


def _identifier_spans(text: str) -> list[tuple[int, int]]:
    """Non-overlapping identifier spans, left to right (earlier patterns win a tie)."""
    found = sorted(
        (match.start(), -match.end())
        for pattern in _IDENTIFIER_PATTERNS
        for match in pattern.finditer(text)
    )
    spans: list[tuple[int, int]] = []
    for start, negative_end in found:
        if not spans or start >= spans[-1][1]:
            spans.append((start, -negative_end))
    return spans


def _x_out(text: str) -> str:
    return "".join("X" if ch.isalnum() else ch for ch in text)


def _mask_segment(segment: str) -> str:
    """A breadcrumb segment: replaced whole when it is itself an identifier-shaped token."""
    text = segment.strip()
    digits = sum(ch.isdigit() for ch in text)
    shaped = _SEGMENT_TOKEN.fullmatch(text) and not _YEAR.fullmatch(text)
    if shaped and (digits >= 6 or (digits >= 4 and any(ch.isalpha() for ch in text))):
        return REDACTION
    for pattern in _IDENTIFIER_PATTERNS:
        segment = pattern.sub(REDACTION, segment)
    return segment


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

    async def mask_blocks(self, blocks: Sequence[MaskBlock]) -> tuple[tuple[MaskBlock, ...], int]:
        """Mask the blocks as one text, keeping each block, its order and its breadcrumb depth.

        Like Shield: an identifier inside one block gets the redaction token; one split over
        blocks is replaced piece by piece with ``X`` so no original digit survives anywhere.
        """
        texts = [block.text for block in blocks]
        spans = _identifier_spans(" ".join(texts))
        masked_texts: list[str] = []
        first, start = 0, 0
        for text in texts:
            end = start + len(text)
            while first < len(spans) and spans[first][1] <= start:
                first += 1
            parts: list[str] = []
            cursor = start
            i = first
            while i < len(spans) and spans[i][0] < end:
                lo, hi = max(spans[i][0], start), min(spans[i][1], end)
                whole = spans[i][0] >= start and spans[i][1] <= end
                parts.append(text[cursor - start : lo - start])
                piece = text[lo - start : hi - start]
                parts.append(REDACTION if whole else _x_out(piece))
                cursor = hi
                i += 1
            parts.append(text[cursor - start :])
            masked_texts.append("".join(parts))
            start = end + 1
        # Shield's rule: a breadcrumb segment equal to a block's text that masking changed takes
        # that block's masked text, so a heading split across blocks is masked in its crumbs too.
        segments: dict[str, str] = {
            text: masked for text, masked in zip(texts, masked_texts, strict=True) if masked != text
        }
        masked = tuple(
            MaskBlock(
                text,
                tuple(segments.setdefault(part, _mask_segment(part)) for part in block.path),
            )
            for block, text in zip(blocks, masked_texts, strict=True)
        )
        return masked, len(spans)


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


def _passages(chunks: Sequence[StoredChunk]) -> list[tuple[object, ...]]:
    return [(chunk.text, chunk.breadcrumb, chunk.page, chunk.boxes) for chunk in chunks]


class FakeChunkStore:
    """Keeps what was written so tests can assert what reached the store."""

    def __init__(self) -> None:
        self.writes: list[ChunkWrite] = []
        self.replaced: list[str] = []
        """The versions a re-read replaced the passages of."""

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

    def _held(self, *key: str) -> int | None:
        """Where in `writes` this family's document with this text is."""
        for index, write in enumerate(self.writes):
            # Keyed on the family as well as the content: the same bytes under a second family
            # are a genuinely new document for that family and must be stored.
            if (write.collection_id, write.doc_family_id, write.content_sha256) == key:
                return index
        return None

    async def compare(
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
        version: str | None = None,
    ) -> StoredMatch:
        del version  # the fake has no version ids
        index = self._held(collection_id, doc_family_id, content_sha256)
        if index is None:
            return StoredMatch.NEW
        same = _passages(self.writes[index].chunks) == _passages(chunks)
        return StoredMatch.CURRENT if same else StoredMatch.OUTDATED

    async def is_published(self, *, collection_id: str, doc_family_id: str) -> bool:
        family = (collection_id, doc_family_id)
        return any((w.collection_id, w.doc_family_id) == family for w in self.writes)

    async def refresh(  # noqa: PLR0913 - one document's write, every argument a keyword
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
        version: str | None = None,
    ) -> None:
        del meta  # the version keeps its own
        if version is not None:  # the fake has no version ids: the family's latest is meant
            family = [(w.collection_id, w.doc_family_id) for w in self.writes]
            index = max(i for i, key in enumerate(family) if key == (collection_id, doc_family_id))
            self.replaced.append(version)
        elif (found := self._held(collection_id, doc_family_id, content_sha256)) is None:
            raise ConnectionError("no version holds this text")
        else:
            index = found
        self.writes[index] = replace(
            self.writes[index], chunks=tuple(chunks), content_sha256=content_sha256
        )

    def stored_chunks(self) -> tuple[StoredChunk, ...]:
        return tuple(chunk for write in self.writes for chunk in write.chunks)


@dataclass(frozen=True, slots=True)
class HeldWrite:
    """One accepted `write_held` call: the document as written, and why it is held."""

    write: ChunkWrite
    findings: tuple[HeldTable, ...]
    personal_data: bool = False


class FakeHeldStore:
    """Keeps held documents apart from published ones, as Vault does: nothing written here is
    in a `FakeChunkStore`, so a test can assert a held document never reached search."""

    def __init__(self) -> None:
        self.writes: list[HeldWrite] = []

    async def write_held(  # noqa: PLR0913 - mirrors the port
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
        findings: Sequence[HeldTable],
        personal_data: bool = False,
    ) -> None:
        if personal_data == bool(findings):
            raise ValueError("a hold is for personal data or for findings, never both")
        self.writes.append(
            HeldWrite(
                ChunkWrite(
                    collection_id=collection_id,
                    doc_family_id=doc_family_id,
                    meta=meta,
                    chunks=tuple(chunks),
                    content_sha256=content_sha256,
                ),
                tuple(findings),
                personal_data,
            )
        )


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

    async def update(self, job: IngestionJob) -> bool:
        if job.job_id in self.lost:
            return False  # as the queue: the outcome of a job this worker lost changes nothing
        self._jobs[job.job_id] = job
        return True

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


class FakeReadReports:
    """Keeps the last report of each job, as Vault does."""

    def __init__(self) -> None:
        self.saved: dict[str, ReadReport] = {}

    async def save(self, job_id: str, report: ReadReport) -> None:
        self.saved[job_id] = report


class FakeOcr:
    """OCR readers that answer from a script, keyed by (route, page).

    A page with no scripted answer reads as empty, the way a reader answers for a blank page.
    A scripted `Exception` is raised: an `OcrUnavailable` to play an outage, a `ValueError` to
    play a reply the adapter could not understand. Every call is recorded, so a test can
    assert which routes were tried, in what order, and that no route was tried twice.
    """

    def __init__(
        self,
        pages: Mapping[tuple[PageRoute, int], Sequence[OcrRegion] | Exception] | None = None,
        *,
        routes: frozenset[PageRoute] = frozenset({PageRoute.OCR_LITE, PageRoute.OCR_VLM}),
        unsure: Mapping[int, float] | None = None,
    ) -> None:
        self._pages = dict(pages or {})
        self._unsure = dict(unsure or {})  # the vision model's doubted tokens, by page
        self._routes = routes
        self.calls: list[tuple[PageRoute, int]] = []
        self.hints: list[tuple[str, ...]] = []

    @property
    def routes(self) -> frozenset[PageRoute]:
        return self._routes

    async def read_page(
        self, image: PageImage, *, route: PageRoute, language_hints: Sequence[str]
    ) -> OcrPage:
        if route not in self._routes:
            raise OcrUnavailable(route.value)
        self.calls.append((route, image.page))
        self.hints.append(tuple(language_hints))
        answer = self._pages.get((route, image.page), ())
        if isinstance(answer, Exception):
            raise answer
        return OcrPage(
            page=image.page,
            width=image.width,
            height=image.height,
            regions=tuple(answer),
            engine=f"fake-{route.value}",
            unsure=self._unsure.get(image.page) if route is PageRoute.OCR_VLM else None,
        )


class FakePageRenderer:
    """Renders any page as a fixed-size placeholder picture and records what was asked.

    The bytes are not a real image: no fake reader looks at them. `page_count` bounds the
    pages that exist, like a real document does.
    """

    def __init__(self, *, width: int = 1000, height: int = 1400, page_count: int = 10_000) -> None:
        self._size = (width, height)
        self._page_count = page_count
        self.calls: list[tuple[tuple[int, ...], int]] = []

    def render(self, payload: bytes, pages: Sequence[int], *, dpi: int) -> tuple[PageImage, ...]:
        del payload
        self.calls.append((tuple(pages), dpi))
        if any(not 1 <= page <= self._page_count for page in pages):
            msg = "page out of range"
            raise ValueError(msg)
        width, height = self._size
        return tuple(PageImage(page, b"fake-page-image", width, height) for page in pages)


class FakePictureReader:
    """Hands back a fixed-size placeholder for any embedded picture and records what was asked.

    The bytes are not a real image: no fake reader looks at them. Like the real reader it
    refuses more than `MAX_PICTURES_PER_READ` ids in one call and an id the file does not have
    (`picture_count` bounds the ids that exist). `failing` scripts an error for one id: an
    `IngestionError` to play a picture the reader refuses, anything else to play a broken reader.
    """

    def __init__(
        self,
        *,
        width: int = 640,
        height: int = 480,
        picture_count: int = 10_000,
        media_type: str = "image/png",
        failing: Mapping[int, Exception] | None = None,
    ) -> None:
        self._size = (width, height)
        self._picture_count = picture_count
        self._media_type = media_type
        self._failing = dict(failing or {})
        self.calls: list[tuple[int, ...]] = []

    async def read(self, payload: bytes, ids: Sequence[int]) -> tuple[PageImage, ...]:
        del payload
        self.calls.append(tuple(ids))
        if len(ids) > MAX_PICTURES_PER_READ:
            raise IngestionError(FailureReason.TOO_LARGE, "picture_count_cap")
        if any(not 1 <= media <= self._picture_count for media in ids):
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "picture_missing")
        for media in ids:
            if media in self._failing:
                raise self._failing[media]
        width, height = self._size
        return tuple(
            PageImage(media, b"fake-picture", width, height, self._media_type) for media in ids
        )
