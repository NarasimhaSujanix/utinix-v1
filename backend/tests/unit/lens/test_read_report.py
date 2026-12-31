"""Read Quality: what the pipeline reports about how well each file was read (KN-06).

A report holds counts, page numbers and codes from closed sets. It is written for a document
that was refused too: that is the one its owner most needs to look at.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.unit.lens.test_pictures import (
    _deck,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _ref,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
)
from tests.unit.lens.test_pipeline_profiles import (
    LITE,
    PDF,
    SCAN,
    TABLE_LINES,
    VLM,
    PdfStub,
    _deps,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _job,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _mismatch_on_page_3,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _ocr,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    _text_region,  # pyright: ignore[reportPrivateUsage] - the lanes' shared test wiring
    paged,
    png,
)
from tests.unit.lens.test_quality import BROKEN_HINDI
from utinix.lens.api import (
    Concern,
    ExtractorRegistry,
    IngestionDeps,
    JobState,
    OcrDeps,
    OcrRegion,
    OcrUnavailable,
    Problem,
    Profile,
    ReadKind,
    ReadReport,
    ingest_object,
)
from utinix.lens.fakes import (
    FakeHeldStore,
    FakeOcr,
    FakePageRenderer,
    FakePictureReader,
    FakeReadReports,
)
from utinix.lens.internal.ocr_quality import (
    _SCRIPT_RANGES,  # pyright: ignore[reportPrivateUsage] - the closed set itself is under test
)
from utinix.lens.ports import SCRIPTS

KNOWLEDGE = _job(Profile.KNOWLEDGE)
HINDI = "बिजली का बिल हर महीने की दस तारीख तक जमा करना होगा, नहीं तो विलंब शुल्क लगेगा।"


async def _report(
    deps: IngestionDeps, state: JobState = JobState.SUCCEEDED, name: str = "doc.pdf"
) -> ReadReport:
    reports = FakeReadReports()
    job = replace(KNOWLEDGE, filename=name)
    result = await ingest_object(replace(deps, reports=reports), job)
    assert result.state is state
    return reports.saved["j1"]


def _scan(ocr: FakeOcr, pages: int = 3, *scanned: int) -> IngestionDeps:
    registry = ExtractorRegistry((PdfStub(paged(pages, *scanned)),))
    return _deps(PDF, registry, ocr=OcrDeps(ocr=ocr, renderer=FakePageRenderer()))


async def test_a_typed_pdf_is_read_from_its_text_and_is_clean() -> None:
    report = await _report(_deps(PDF, ExtractorRegistry((PdfStub(paged(3)),))))
    assert (report.kind, report.pages, report.parts, report.clean) == (ReadKind.TYPED, 3, 3, 3)
    assert (report.quality, report.concerns, report.scripts) == (100, (), ("latin",))


async def test_a_page_the_vision_model_guessed_at_is_not_clean() -> None:
    answers = {(VLM, 2): _text_region(), (VLM, 3): _text_region()}
    report = await _report(_scan(FakeOcr(answers, unsure={2: 0.004, 3: 0.24}), 3, 2, 3))
    assert report.kind is ReadKind.SCANNED
    assert report.concerns == (Concern(3, Problem.UNSURE),)
    assert (report.parts, report.clean, report.quality) == (3, 2, 66)  # never rounded up


async def test_a_line_reading_with_unsure_lines_is_not_clean() -> None:
    lines = tuple(
        OcrRegion("line", f"{n} {SCAN}", (100, 100 + 40 * n, 900, 130 + 40 * n), score)
        for n, score in enumerate((0.98, 0.98, 0.84))
    )
    ocr = FakeOcr({(LITE, 1): lines}, routes=frozenset({LITE}))
    assert (await _report(_scan(ocr, 1, 1))).concerns == (Concern(1, Problem.UNSURE),)


async def test_a_held_table_is_named_with_its_page() -> None:
    report = await _report(_mismatch_on_page_3(held_store=FakeHeldStore()), JobState.HELD)
    assert report.concerns == (Concern(3, Problem.TABLE_NUMBERS),)
    assert (report.tables, report.tables_clean, report.quality) == (1, 0, 66)


async def test_a_document_held_for_personal_data_gets_its_report_too() -> None:
    """Held by its collection's rule (AD-KN-02), not for how it was read: nothing is in doubt."""
    document = paged(2)
    first = replace(document.blocks[0], text=f"{SCAN} {document.blocks[0].text}")
    document = replace(document, blocks=(first, *document.blocks[1:]))
    reports, held = FakeReadReports(), FakeHeldStore()
    deps = _deps(PDF, ExtractorRegistry((PdfStub(document),)), reports=reports, held_store=held)
    result = await ingest_object(deps, replace(KNOWLEDGE, hold_personal_data=True))

    assert result.state is JobState.HELD
    assert [write.personal_data for write in held.writes] == [True]
    report = reports.saved["j1"]
    assert (report.parts, report.clean, report.concerns) == (2, 2, ())


async def test_a_table_nobody_could_check_is_not_called_recovered() -> None:
    cells = "".join(f"<tr><td>{n}</td><td>{n * 7}</td></tr>" for n in range(10, 16))
    table = (OcrRegion("table", f"<table>{cells}</table>", (100, 300, 900, 500)),)
    ocr = FakeOcr({(VLM, 1): table}, routes=frozenset({VLM}))
    report = await _report(_scan(ocr, 1, 1))
    assert report.concerns == (Concern(1, Problem.TABLE_UNCHECKED),)
    assert (report.tables, report.tables_clean) == (1, 0)


async def test_a_table_both_readers_agree_on_is_recovered() -> None:
    rows = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in line.content.split()) + "</tr>"
        for line in TABLE_LINES
    )
    table = (OcrRegion("table", f"<table>{rows}</table>", (100, 300, 900, 500)),)
    report = await _report(_scan(FakeOcr({(VLM, 1): table, (LITE, 1): TABLE_LINES}), 1, 1))
    assert (report.tables, report.tables_clean, report.quality) == (1, 1, 100)


async def test_a_refused_document_reports_the_pages_nothing_could_read() -> None:
    garbled = (OcrRegion("text", "\ufffd" * 80, (100, 100, 900, 220)),)
    ocr = FakeOcr({(VLM, 3): garbled, (LITE, 3): garbled, (VLM, 2): _text_region()})
    report = await _report(_scan(ocr, 3, 2, 3), JobState.QUARANTINED)
    assert report.concerns == (Concern(3, Problem.NOT_READ),)
    assert (report.parts, report.clean) == (3, 2)


async def test_a_scanned_page_left_out_without_ocr_is_reported() -> None:
    """One scan among many text pages does not refuse the document, so the report has to say it."""
    deps = _deps(PDF, ExtractorRegistry((PdfStub(paged(10, 4)),)))
    report = await _report(deps)
    assert report.kind is ReadKind.TYPED
    assert report.concerns == (Concern(4, Problem.NOT_READ),)
    assert report.quality == 90


async def test_the_scripts_of_a_page_are_reported() -> None:
    answers = {(VLM, 2): _text_region(HINDI)}
    report = await _report(_scan(FakeOcr(answers), 2, 2))
    assert report.scripts == ("devanagari", "latin")


def test_every_script_the_gate_knows_may_be_reported() -> None:
    assert {name for _, _, name in _SCRIPT_RANGES} == SCRIPTS


async def test_a_photo_is_one_scanned_page() -> None:
    report = await _report(_deps(png(), ocr=_ocr({(VLM, 1): _text_region()})), name="meter.png")
    assert (report.kind, report.pages, report.parts) == (ReadKind.SCANNED, 1, 1)


async def test_a_file_without_pages_counts_as_one_part() -> None:
    reports = FakeReadReports()
    deps = _deps(b"Slab,Rate,Fixed\n0-50,1.95,40\n51-100,3.10,60\n", reports=reports)
    await ingest_object(deps, replace(KNOWLEDGE, filename="tariff.csv"))
    report = reports.saved["j1"]
    assert (report.kind, report.pages, report.parts) == (ReadKind.SPREADSHEET, None, 1)
    assert (report.tables, report.tables_clean, report.quality) == (1, 1, 100)


async def test_a_picture_nobody_read_counts_against_the_file() -> None:
    deps = _deps(PDF, ExtractorRegistry((PdfStub(_deck(_ref(1))),)))  # no OCR deployed
    report = await _report(deps)
    assert report.concerns == (Concern(None, Problem.PICTURE_NOT_READ),)
    assert (report.parts, report.clean, report.quality) == (2, 1, 50)


async def test_a_picture_the_reader_guessed_at_is_not_clean() -> None:
    ocr = OcrDeps(
        ocr=FakeOcr({(VLM, 1): _text_region()}, unsure={1: 0.5}), pictures=FakePictureReader()
    )
    deps = _deps(PDF, ExtractorRegistry((PdfStub(_deck(_ref(1))),)), ocr=ocr)
    report = await _report(deps)
    assert report.concerns == (Concern(None, Problem.UNSURE),)
    assert (report.parts, report.clean) == (2, 1)


async def test_broken_hindi_kept_from_the_file_is_in_doubt_and_not_unread() -> None:
    document = paged(1)
    document = replace(document, blocks=(replace(document.blocks[0], text=BROKEN_HINDI),))
    report = await _report(_deps(PDF, ExtractorRegistry((PdfStub(document),))))
    assert report.kind is ReadKind.TYPED
    assert report.concerns == (Concern(1, Problem.UNSURE),)


async def test_an_outage_reports_nothing_because_the_job_runs_again() -> None:
    reports = FakeReadReports()
    deps = _scan(FakeOcr({(VLM, 1): OcrUnavailable("ocr")}), 1, 1)
    result = await ingest_object(replace(deps, reports=reports), KNOWLEDGE)
    assert result.state is JobState.FAILED
    assert reports.saved == {}


async def test_a_file_refused_before_it_was_opened_has_no_report() -> None:
    reports = FakeReadReports()
    result = await ingest_object(_deps(b"MZ\x90\x00" * 40, reports=reports), KNOWLEDGE)
    assert result.state is JobState.QUARANTINED
    assert reports.saved == {}


async def test_a_report_that_cannot_be_stored_does_not_undo_the_ingestion() -> None:
    class Down(FakeReadReports):
        async def save(self, job_id: str, report: ReadReport) -> None:
            raise ConnectionError

    deps = _deps(PDF, ExtractorRegistry((PdfStub(paged(1)),)), reports=Down())
    assert (await ingest_object(deps, KNOWLEDGE)).state is JobState.SUCCEEDED


@pytest.mark.parametrize(
    "bad",
    [{"clean": 4}, {"parts": 0}, {"tables_clean": 2}, {"scripts": ("Ravi Kumar",)}, {"pages": 0}],
)
def test_a_report_that_does_not_add_up_is_refused(bad: dict[str, object]) -> None:
    good = ReadReport(ReadKind.TYPED, pages=3, parts=3, clean=3, tables=1, tables_clean=1)
    with pytest.raises(ValueError, match="read report"):
        replace(good, **bad)
