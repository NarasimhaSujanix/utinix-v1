"""The mask stage: every block goes to the masker together and keeps its structure (#93, I-6).

Unit tests over ``FakeMask``. The same shapes over the real Shield are in
``tests/unit/test_api_lens_mask_blocks.py``.
"""

from __future__ import annotations

import time
from collections.abc import Sequence

import pytest

from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    IngestionDeps,
    IngestionError,
    JobState,
    MaskBlock,
    MaskPort,
    ParsedDocument,
    default_registry,
    ingest_object,
)
from utinix.lens.fakes import (
    REDACTION,
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.lens.internal.chunks import chunk_document
from utinix.lens.internal.failures import FailureReason
from utinix.lens.internal.pipeline import _mask_document  # pyright: ignore[reportPrivateUsage] - the stage under test
from utinix.lens.ports import Embedding, IngestionJob

SVC = "KA1234567"


class _RecordingEmbedder:
    def __init__(self) -> None:
        self.inputs: list[str] = []
        self._inner = FakeEmbedder()

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        self.inputs.extend(texts)
        return await self._inner.embed(texts)


def _document(*blocks: Block, title: str = "t") -> ParsedDocument:
    return ParsedDocument(meta=DocumentMeta(title=title, media_type="text/plain"), blocks=blocks)


async def test_identifier_split_across_blocks_keeps_structure() -> None:
    document = _document(
        Block(BlockKind.HEADING, "Holder", 1, ("Holder",)),
        Block(BlockKind.PARAGRAPH, "Aadhaar 2345 6789", 1, ("Holder",)),
        Block(BlockKind.PARAGRAPH, "0124 is on file", 2, ("Holder",)),
    )
    masked = await _mask_document(FakeMask(), document)
    assert masked.redaction_count == 1
    assert [b.kind for b in masked.blocks] == [b.kind for b in document.blocks]
    assert [b.page for b in masked.blocks] == [1, 1, 2]
    assert [b.path for b in masked.blocks] == [("Holder",)] * 3
    joined = " ".join(b.text for b in masked.blocks)
    for digits in ("2345", "6789", "0124"):
        assert digits not in joined


async def test_a_match_inside_one_block_gets_the_redaction_token() -> None:
    document = _document(Block(BlockKind.PARAGRAPH, "Call 9876543210 now.", 1))
    masked = await _mask_document(FakeMask(), document)
    assert masked.blocks[0].text == f"Call {REDACTION} now."
    assert masked.redaction_count == 1


async def test_the_store_time_net_masks_breadcrumbs() -> None:
    """A parser that leaks an identifier into a breadcrumb is caught at the mask stage."""
    document = _document(
        Block(BlockKind.PARAGRAPH, "Units consumed 120 in April. " * 4, None, ("consumers", SVC))
    )
    masked = await _mask_document(FakeMask(), document)
    assert masked.blocks[0].path == ("consumers", REDACTION)


async def test_the_title_is_masked_too() -> None:
    masked = await _mask_document(
        FakeMask(), _document(Block(BlockKind.PARAGRAPH, "body", 1), title="File 9876543210")
    )
    assert masked.meta.title == f"File {REDACTION}"


async def test_identifiers_masked_everywhere() -> None:
    md = (
        "# Consumer 1234 5678 9012\n\nAadhaar 2345 6789 0124 and mobile +91 98765 43210.\n\n"
        "Consumer number 12-3456789012 and service no 112233445566.\n\n"
        "| Name | Phone |\n|---|---|\n| Ravi | 9876543210 |\n"
    )
    embedder = _RecordingEmbedder()
    chunks = FakeChunkStore()
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": md.encode()}),
        mask=FakeMask(),
        embedder=embedder,
        chunks=chunks,
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
    )
    job = IngestionJob(
        job_id="j1", collection_id="c1", object_ref="o1", doc_family_id="f1", filename="pii.md"
    )
    result = await ingest_object(deps, job)
    assert result.state is JobState.SUCCEEDED
    write = chunks.writes[0]
    stored = [write.meta.title, *embedder.inputs]
    for chunk in write.chunks:
        stored += [chunk.text, *chunk.breadcrumb]
    secrets = ("1234 5678 9012", "2345 6789 0124", "98765 43210", "3456789012", "112233445566")
    for secret in (*secrets, "9876543210"):
        assert not any(secret in text for text in stored), secret
    assert write.meta.title == f"Consumer {REDACTION}"
    assert all(chunk.breadcrumb == (f"Consumer {REDACTION}",) for chunk in write.chunks)


class _Reshaping:
    """A masker that breaks the contract: it drops a block."""

    async def mask(self, text: str) -> tuple[str, int]:
        return text, 0

    async def mask_blocks(self, blocks: Sequence[MaskBlock]) -> tuple[tuple[MaskBlock, ...], int]:
        return tuple(blocks[:-1]), 0


class _Flattening(_Reshaping):
    """A masker that breaks the contract: it shortens a breadcrumb."""

    async def mask_blocks(self, blocks: Sequence[MaskBlock]) -> tuple[tuple[MaskBlock, ...], int]:
        return tuple(MaskBlock(b.text, b.path[:-1]) for b in blocks), 0


@pytest.mark.parametrize("masker", [_Reshaping(), _Flattening()])
async def test_a_masker_that_reshapes_the_document_is_refused(masker: MaskPort) -> None:
    document = _document(
        Block(BlockKind.PARAGRAPH, "one", 1, ("A",)), Block(BlockKind.PARAGRAPH, "two", 1, ("A",))
    )
    with pytest.raises(IngestionError) as info:
        await _mask_document(masker, document)
    assert info.value.reason is FailureReason.EXTRACTION_FAILED
    assert info.value.detail_code == "mask_reshaped_document"


async def test_hostile_input_masks_in_linear_time() -> None:
    blocks = tuple(Block(BlockKind.PARAGRAPH, "1 " * 400, 1, ("h",)) for _ in range(300))
    started = time.perf_counter()
    masked = await _mask_document(FakeMask(), _document(*blocks))
    elapsed = time.perf_counter() - started
    assert len(masked.blocks) == 300
    assert elapsed < 5.0, elapsed  # 240k characters; a quadratic masker takes minutes


async def test_chunk_spans_index_into_the_masked_text() -> None:
    """Masking changes lengths ("9876543210" -> "[REDACTED]"); spans must follow the masked text."""
    blocks = tuple(
        Block(BlockKind.PARAGRAPH, f"Row {n}: call 9876543210 or 1234 5678 9012. " * 6, 1, ("A",))
        for n in range(40)
    )
    masked = await _mask_document(FakeMask(), _document(*blocks))
    text = masked.text()
    chunks = chunk_document(masked)
    assert len(chunks) > 1
    assert all(text[c.span.start : c.span.end] == c.text for c in chunks)
    assert "9876543210" not in text


def _deps(masker: object, payload: bytes) -> tuple[IngestionDeps, FakeChunkStore]:
    chunks = FakeChunkStore()
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": payload}),
        mask=masker,  # pyright: ignore[reportArgumentType] - a test double
        embedder=FakeEmbedder(),
        chunks=chunks,
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
    )
    return deps, chunks


_JOB = IngestionJob(
    job_id="j1", collection_id="c1", object_ref="o1", doc_family_id="f1", filename="a.txt"
)


class _Raising(FakeMask):
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def mask_blocks(self, blocks: Sequence[MaskBlock]) -> tuple[tuple[MaskBlock, ...], int]:
        raise self._error


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (ConnectionError("shield down"), JobState.FAILED),
        (RuntimeError("shield bug"), JobState.QUARANTINED),
    ],
)
async def test_a_failing_masker_stores_nothing_and_fails_with_a_typed_record(
    error: Exception, state: JobState
) -> None:
    deps, chunks = _deps(_Raising(error), b"Aadhaar 1234 5678 9012 is on file for the holder.")
    result = await ingest_object(deps, _JOB)
    assert result.state is state
    assert result.failure is not None
    assert chunks.writes == []


async def test_a_heading_title_split_with_the_next_block_is_masked() -> None:
    """An identifier that starts in the title heading and ends in the next block leaves no
    fragment in the title or in any embedding header."""
    embedder = _RecordingEmbedder()
    chunks = FakeChunkStore()
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": b"# Consumer 1234 5678\n\n9012 is the last group."}),
        mask=FakeMask(),
        embedder=embedder,
        chunks=chunks,
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
    )
    job = IngestionJob(
        job_id="j1", collection_id="c1", object_ref="o1", doc_family_id="f1", filename="a.md"
    )
    result = await ingest_object(deps, job)
    assert result.state is JobState.SUCCEEDED
    stored = [chunks.writes[0].meta.title, *embedder.inputs]
    for fragment in ("1234", "5678", "9012"):
        assert not any(fragment in text for text in stored), fragment


async def test_a_supplied_title_split_with_the_next_block_is_masked() -> None:
    document = _document(
        Block(BlockKind.PARAGRAPH, "9012 is the last group on file.", 1), title="Consumer 1234 5678"
    )
    masked = await _mask_document(FakeMask(), document)
    assert "1234" not in masked.meta.title
    assert "5678" not in masked.meta.title
