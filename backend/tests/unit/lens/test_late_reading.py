"""A worker that lost its job saves no Read Quality late (KN-06, review of #738).

The lease ran out and another worker took the job over, finished it and saved its report; an
owner may have accepted that report since. Saving again replaces the report and takes the
acceptance back, so the worker that no longer holds the job must save nothing, and must not
record or audit an outcome that is not the job's.
"""

from __future__ import annotations

from dataclasses import replace

from tests.unit.lens.test_keep_good_pages import (
    GARBLED,
    _file,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _unreadable,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
)
from tests.unit.lens.test_pipeline_profiles import (
    LITE,
    PDF,
    VLM,
    PdfStub,
    _deps,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _job,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _stored,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _text_region,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    paged,
)
from utinix.lens.api import (
    ExtractorRegistry,
    IngestionDeps,
    JobState,
    Profile,
    ReadKind,
    ReadReport,
    ingest_object,
)
from utinix.lens.fakes import FakeAudit, FakeJobStore, FakeOcr, FakeReadReports

CLAIMED = replace(_job(Profile.KNOWLEDGE), state=JobState.RUNNING)
# What the worker that took the job over saved, and an owner may have accepted since.
NEWER = ReadReport(ReadKind.TYPED, pages=1, parts=1, clean=1)


def _taken_over(deps: IngestionDeps) -> tuple[FakeReadReports, FakeAudit]:
    """Another worker holds the job now and its report is the one in the store."""
    assert isinstance(deps.jobs, FakeJobStore)
    assert isinstance(deps.reports, FakeReadReports)
    assert isinstance(deps.audit, FakeAudit)
    deps.jobs.lost.add(CLAIMED.job_id)
    deps.reports.saved[CLAIMED.job_id] = NEWER
    return deps.reports, deps.audit


async def test_a_late_refusal_leaves_the_report_of_the_worker_that_took_over() -> None:
    ocr = FakeOcr({(VLM, 3): GARBLED, (LITE, 3): GARBLED, (VLM, 2): _text_region()})
    deps = _file(paged(3, 2, 3), ocr)
    reports, audit = _taken_over(deps)

    result = await ingest_object(deps, CLAIMED)

    assert reports.saved == {"j1": NEWER}
    assert result == CLAIMED, "the refusal is not the job's outcome: it was not recorded"
    assert audit.events == []
    assert await deps.jobs.get("j1") is None


async def test_the_same_text_found_late_leaves_the_report_and_audits_nothing_twice() -> None:
    """The other worker published already, so the late one finds its text stored and embeds
    nothing: no claim check on the way, and the report was saved a second time."""
    deps = _deps(PDF, ExtractorRegistry((PdfStub(paged(3)),)), reports=FakeReadReports())
    assert (await ingest_object(deps, CLAIMED)).state is JobState.SUCCEEDED
    done = await deps.jobs.get("j1")
    reports, audit = _taken_over(deps)

    result = await ingest_object(deps, CLAIMED)

    assert reports.saved == {"j1": NEWER}
    assert result == CLAIMED
    assert [entry.event for entry in audit.events] == ["document_ingested"]
    assert await deps.jobs.get("j1") == done


async def test_a_page_is_not_marked_unread_for_a_job_another_worker_holds() -> None:
    """The mark is saved before the passages, which is before the claim check at the store."""
    deps = _file(paged(5, 4), _unreadable(4))
    reports, audit = _taken_over(deps)

    result = await ingest_object(deps, CLAIMED)

    assert reports.saved == {"j1": NEWER}
    assert result == CLAIMED
    assert (_stored(deps), audit.events) == ([], [])
