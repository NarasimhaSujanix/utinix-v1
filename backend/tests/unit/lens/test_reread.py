"""An owner asks for a file to be read again (KN-06): the version people search keeps its dates
and gets the new passages, or it stays exactly as it was."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from tests.unit.lens.test_pictures import (
    _deck,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _ref,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
)
from tests.unit.lens.test_pipeline_profiles import (
    PDF,
    PdfStub,
    _deps,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _job,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _mismatch_on_page_3,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    paged,
)
from utinix.lens.api import (
    Block,
    BlockKind,
    ExtractorRegistry,
    IngestionDeps,
    JobState,
    ParsedDocument,
    Profile,
    ingest_object,
)
from utinix.lens.fakes import FakeChunkStore, FakeHeldStore

FIRST = _job(Profile.KNOWLEDGE, effective_from=date(2026, 4, 1))
AGAIN = replace(FIRST, job_id="j2", effective_from=None, replaces_version="v1")


def _reads(text: str, chunks: FakeChunkStore) -> IngestionDeps:
    """A pipeline whose parser finds `text` on the file's one page."""
    page = replace(paged(1), blocks=(Block(BlockKind.PARAGRAPH, text * 6, 1),))
    return _parsed(page, chunks)


def _parsed(document: ParsedDocument, chunks: FakeChunkStore) -> IngestionDeps:
    return _deps(PDF, ExtractorRegistry((PdfStub(document),)), chunks=chunks)


async def test_other_text_replaces_the_passages_and_keeps_the_period() -> None:
    chunks = FakeChunkStore()
    await ingest_object(_reads("Tbe fee is due on Mouday every week. ", chunks), FIRST)
    result = await ingest_object(_reads("The fee is due on Monday every week. ", chunks), AGAIN)

    assert result.state is JobState.SUCCEEDED
    (version,) = chunks.writes  # still one version, not a second one beside it
    assert "Monday" in version.chunks[0].text
    assert "Mouday" not in version.chunks[0].text
    assert version.meta.effective_from == date(2026, 4, 1)
    assert chunks.replaced == ["v1"]


async def test_the_same_reading_changes_nothing() -> None:
    chunks = FakeChunkStore()
    await ingest_object(_reads("The fee is due on Monday every week. ", chunks), FIRST)
    result = await ingest_object(_reads("The fee is due on Monday every week. ", chunks), AGAIN)
    assert result.state is JobState.SUCCEEDED
    assert chunks.replaced == []


async def test_doubtful_numbers_never_replace_passages_people_search() -> None:
    chunks, held = FakeChunkStore(), FakeHeldStore()
    await ingest_object(_reads("The fee is due on Monday every week. ", chunks), FIRST)
    before = list(chunks.writes)
    deps = _mismatch_on_page_3(held_store=held, chunks=chunks)
    result = await ingest_object(deps, AGAIN)

    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.pages) == ("digit_mismatch", (3,))
    assert (chunks.writes, held.writes) == (before, [])


@pytest.mark.parametrize(
    ("document", "pages"), [(paged(10, 4), (4,)), (_deck(_ref(1)), ())], ids=["page", "picture"]
)
async def test_a_reading_that_left_something_out_never_replaces_passages(
    document: ParsedDocument, pages: tuple[int, ...]
) -> None:
    """No OCR is deployed any more: the page or picture may be what people search for now."""
    chunks = FakeChunkStore()
    await ingest_object(_reads("The fee is due on Monday every week. ", chunks), FIRST)
    before = list(chunks.writes)
    result = await ingest_object(_parsed(document, chunks), AGAIN)

    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.pages) == ("ocr_quality", pages)
    assert chunks.writes == before
    # The same file as a new upload is published, and its report names what is missing.
    assert (await ingest_object(_parsed(document, chunks), FIRST)).state is JobState.SUCCEEDED


async def test_personal_data_a_collection_holds_never_replaces_passages_unreviewed() -> None:
    """A held draft cannot replace passages in place, so the reading is refused (AD-KN-02)."""
    chunks, held = FakeChunkStore(), FakeHeldStore()
    await ingest_object(_reads("The fee is due on Monday every week. ", chunks), FIRST)
    before = list(chunks.writes)
    deps = replace(_reads("The fee of Aadhaar 1234 5678 9012 is due. ", chunks), held_store=held)
    result = await ingest_object(deps, replace(AGAIN, hold_personal_data=True))

    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert result.failure.detail_code == "personal_data_review"
    assert (chunks.writes, held.writes) == (before, [])


@pytest.mark.parametrize("replaces", [None, "v1"])
async def test_an_end_date_in_the_text_stops_a_new_file_and_not_a_reread(
    replaces: str | None,
) -> None:
    """The version's period was settled when it was filed: reading it again does not end it."""
    chunks = FakeChunkStore()
    await ingest_object(_reads("The fee is due on Monday every week. ", chunks), FIRST)
    text = "This circular is valid up to 31.03.2024. The fee is due on Monday. "
    result = await ingest_object(_reads(text, chunks), replace(AGAIN, replaces_version=replaces))
    expected = JobState.QUARANTINED if replaces is None else JobState.SUCCEEDED
    assert result.state is expected
