"""Docling documents mapped to Lens blocks, built from docling-core types in the test."""

from __future__ import annotations

import re

import pytest
from docling_core.types.doc.base import BoundingBox, Size
from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.common.reference import ProvenanceItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.table.table_data import TableCell, TableData
from docling_core.types.doc.labels import DocItemLabel

from utinix.lens.api import BlockKind, DocumentMeta, IngestionDeps, ParsedDocument, ingest_object
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.lens.internal.extractors.docling_map import SUBCLAUSE, clause_level, docling_to_parsed
from utinix.lens.internal.registry import ExtractorRegistry
from utinix.lens.ports import IngestionJob, JobState

META = DocumentMeta(title="", media_type="application/pdf")


def _prov(page: int) -> ProvenanceItem:
    return ProvenanceItem(page_no=page, bbox=BoundingBox(l=0, t=0, r=1, b=1), charspan=(0, 1))


def _doc(pages: int = 1) -> DoclingDocument:
    doc = DoclingDocument(name="t")
    for number in range(1, pages + 1):
        doc.add_page(page_no=number, size=Size(width=100, height=100))
    return doc


def _table(doc: DoclingDocument, rows: list[list[str]], *, header_rows: int, page: int = 1) -> None:
    cells = [
        TableCell(
            text=text,
            start_row_offset_idx=r,
            end_row_offset_idx=r + 1,
            start_col_offset_idx=c,
            end_col_offset_idx=c + 1,
            column_header=r < header_rows,
        )
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
    ]
    data = TableData(table_cells=cells, num_rows=len(rows), num_cols=len(rows[0]))
    doc.add_table(data=data, prov=_prov(page))


def _headings(doc: DoclingDocument, titles: list[str], level: int = 1) -> None:
    for title in titles:
        doc.add_heading(text=title, level=level, prov=_prov(1))


def test_title_is_root_heading_level_0() -> None:
    doc = _doc()
    doc.add_title(text="Tariff  Order", prov=_prov(1))
    doc.add_heading(text="1 Scope", level=1, prov=_prov(1))
    doc.add_text(label=DocItemLabel.TEXT, text="Body.", prov=_prov(1))
    parsed = docling_to_parsed(doc, META)
    assert parsed.blocks[0].kind is BlockKind.HEADING
    assert parsed.blocks[0].path == ("Tariff Order",)
    assert parsed.blocks[2].path == ("Tariff Order", "1 Scope")


def test_clause_level() -> None:
    assert [clause_level(t) for t in ("3 Leave", "3.2 Earned", "3.2.1 Carry", "3.")] == [1, 2, 3, 1]
    for text in ("Annexure A", "Annex B", "Appendix 1", "Schedule II"):
        assert clause_level(text) == 1
    assert clause_level("(a) text") == SUBCLAUSE
    assert clause_level("(iv)") == SUBCLAUSE
    assert clause_level("Introduction") is None
    assert clause_level("Annexation") is None
    assert clause_level("Annexure-A") == 1
    for text in (
        "Annexure A \u2013 Tariff Schedule",
        "Annexure A Forms",
        "Appendix A (Forms)",
        "Schedule II",
    ):
        assert clause_level(text) == 1
    for text in (
        "Schedule of Rates",
        "Annex to the Order",
        "Appendix to Circular",
        "Schedule civil works",
    ):
        assert clause_level(text) is None


def test_clause_numbers_set_heading_levels() -> None:
    doc = _doc()
    _headings(doc, ["3 Leave", "3.2 Earned leave", "3.2.1 Carry over", "4 Pay"])
    paths = [b.path for b in docling_to_parsed(doc, META).blocks]
    assert paths == [
        ("3 Leave",),
        ("3 Leave", "3.2 Earned leave"),
        ("3 Leave", "3.2 Earned leave", "3.2.1 Carry over"),
        ("4 Pay",),
    ]


def test_subclause_nests_under_deepest_clause() -> None:
    doc = _doc()
    _headings(doc, ["3 Leave", "3.2 Earned leave", "(a) First", "(b) Second", "3.3 Casual"])
    paths = [b.path for b in docling_to_parsed(doc, META).blocks]
    assert paths[2] == ("3 Leave", "3.2 Earned leave", "(a) First")
    assert paths[3] == ("3 Leave", "3.2 Earned leave", "(b) Second")
    assert paths[4] == ("3 Leave", "3.3 Casual")


def test_unnumbered_headers_use_docling_level() -> None:
    doc = _doc()
    doc.add_heading(text="Overview", level=1, prov=_prov(1))
    doc.add_heading(text="Details", level=2, prov=_prov(1))
    doc.add_heading(text="Summary", level=1, prov=_prov(1))
    paths = [b.path for b in docling_to_parsed(doc, META).blocks]
    assert paths == [("Overview",), ("Overview", "Details"), ("Summary",)]


def test_paragraph_list_caption_kinds() -> None:
    doc = _doc()
    for label, text in (
        (DocItemLabel.TEXT, "a"),
        (DocItemLabel.FOOTNOTE, "b"),
        (DocItemLabel.CODE, "c"),
        (DocItemLabel.FORMULA, "d"),
        (DocItemLabel.LIST_ITEM, "e"),
        (DocItemLabel.CAPTION, "f"),
        (DocItemLabel.PARAGRAPH, "g"),
    ):
        parent = doc.add_list_group() if label is DocItemLabel.LIST_ITEM else None
        doc.add_text(label=label, text=text, prov=_prov(1), parent=parent)
    doc.add_picture(prov=_prov(1))
    kinds = [b.kind for b in docling_to_parsed(doc, META).blocks]
    assert kinds == [
        *[BlockKind.PARAGRAPH] * 4,
        BlockKind.LIST_ITEM,
        BlockKind.CAPTION,
        BlockKind.PARAGRAPH,
    ]


def test_table_becomes_one_block_per_row_with_headers() -> None:
    doc = _doc()
    _table(doc, [["Slab", "Rate"], ["0-100", "4.5"], ["101-200", "6"]], header_rows=1)
    blocks = docling_to_parsed(doc, META).blocks
    assert [(b.kind, b.text) for b in blocks] == [
        (BlockKind.TABLE, "Slab: 0-100 | Rate: 4.5"),
        (BlockKind.TABLE, "Slab: 101-200 | Rate: 6"),
    ]


def _span_table(doc: DoclingDocument, cells: list[tuple[str, int, int, int, int, bool]]) -> None:
    table_cells = [
        TableCell(
            text=text,
            start_row_offset_idx=r0,
            end_row_offset_idx=r1,
            start_col_offset_idx=c0,
            end_col_offset_idx=c1,
            column_header=header,
        )
        for text, r0, r1, c0, c1, header in cells
    ]
    data = TableData(table_cells=table_cells, num_rows=3, num_cols=2)
    doc.add_table(data=data, prov=_prov(1))


def test_multi_row_headers_use_colspan() -> None:
    doc = _doc()
    _span_table(
        doc,
        [
            ("Tariff", 0, 1, 0, 2, True),
            ("Slab", 1, 2, 0, 1, True),
            ("Rate", 1, 2, 1, 2, True),
            ("0-100", 2, 3, 0, 1, False),
            ("4.5", 2, 3, 1, 2, False),
        ],
    )
    assert docling_to_parsed(doc, META).blocks[0].text == (
        "Tariff / Slab: 0-100 | Tariff / Rate: 4.5"
    )


def test_rowspan_header_next_to_two_row_header_is_not_duplicated() -> None:
    doc = _doc()
    _span_table(
        doc,
        [
            ("Category", 0, 2, 0, 1, True),
            ("Tariff", 0, 1, 1, 2, True),
            ("Rate", 1, 2, 1, 2, True),
            ("Domestic", 2, 3, 0, 1, False),
            ("4.5", 2, 3, 1, 2, False),
        ],
    )
    assert docling_to_parsed(doc, META).blocks[0].text == "Category: Domestic | Tariff / Rate: 4.5"


def test_rowspan_body_cell_fills_following_rows() -> None:
    doc = _doc()
    _span_table(
        doc,
        [
            ("Category", 0, 1, 0, 1, True),
            ("Rate", 0, 1, 1, 2, True),
            ("Domestic", 1, 3, 0, 1, False),
            ("4.5", 1, 2, 1, 2, False),
            ("5.5", 2, 3, 1, 2, False),
        ],
    )
    assert [b.text for b in docling_to_parsed(doc, META).blocks] == [
        "Category: Domestic | Rate: 4.5",
        "Category: Domestic | Rate: 5.5",
    ]


def test_table_continued_on_next_page_reuses_headers() -> None:
    doc = _doc(pages=2)
    _table(doc, [["Slab", "Rate"], ["0-100", "4.5"]], header_rows=1, page=1)
    _table(doc, [["101-200", "6"]], header_rows=0, page=2)
    blocks = docling_to_parsed(doc, META).blocks
    assert [(b.text, b.page) for b in blocks] == [
        ("Slab: 0-100 | Rate: 4.5", 1),
        ("Slab: 101-200 | Rate: 6", 2),
    ]


def test_headerless_table_after_prose_does_not_reuse_headers() -> None:
    doc = _doc()
    _table(doc, [["Slab", "Rate"], ["0-100", "4.5"]], header_rows=1)
    doc.add_text(label=DocItemLabel.TEXT, text="Note.", prov=_prov(1))
    _table(doc, [["x", "y"]], header_rows=0)
    assert docling_to_parsed(doc, META).blocks[-1].text == "column_1: x | column_2: y"


def test_furniture_is_dropped() -> None:
    doc = _doc()
    doc.add_text(
        label=DocItemLabel.PAGE_HEADER,
        text="Running head",
        prov=_prov(1),
        content_layer=ContentLayer.FURNITURE,
    )
    doc.add_text(label=DocItemLabel.PAGE_FOOTER, text="Page 1", prov=_prov(1))
    doc.add_text(label=DocItemLabel.TEXT, text="Body.", prov=_prov(1))
    assert [b.text for b in docling_to_parsed(doc, META).blocks] == ["Body."]


def test_every_block_has_its_page() -> None:
    doc = _doc(pages=3)
    doc.add_text(label=DocItemLabel.TEXT, text="one", prov=_prov(1))
    doc.add_heading(text="2 Two", level=1, prov=_prov(2))
    doc.add_text(label=DocItemLabel.TEXT, text="three", prov=_prov(3))
    doc.add_text(label=DocItemLabel.TEXT, text="none")
    assert [b.page for b in docling_to_parsed(doc, META).blocks] == [1, 2, 3, None]


def test_page_count_set_and_title_empty() -> None:
    assert docling_to_parsed(_doc(pages=4), META).meta.page_count == 4
    assert docling_to_parsed(DoclingDocument(name="t"), META).meta.page_count is None
    assert docling_to_parsed(_doc(), META).meta.title == ""


class _Stub:
    def __init__(self, parsed: ParsedDocument) -> None:
        self._parsed = parsed

    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({"text/plain"})

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        del payload, meta
        return self._parsed


async def test_identifiers_in_table_row_and_heading_never_reach_the_store() -> None:
    doc = _doc()
    doc.add_heading(text="3 Aadhaar 1234 5678 9012", level=1, prov=_prov(1))
    _table(doc, [["Name", "Phone"], ["A", "9876543210"]], header_rows=1)
    parsed = docling_to_parsed(doc, DocumentMeta(title="", media_type="text/plain"))
    chunks = FakeChunkStore()
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": b"x"}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=chunks,
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=ExtractorRegistry([_Stub(parsed)]),
    )
    job = IngestionJob(
        job_id="j1",
        collection_id="c1",
        object_ref="o1",
        doc_family_id="f1",
        state=JobState.PENDING,
        filename="doc.txt",
    )
    result = await ingest_object(deps, job)
    assert result.state is JobState.SUCCEEDED
    stored = chunks.stored_chunks()
    assert stored
    pattern = re.compile(r"\d{4}\s?\d{4}\s?\d{4}|\d{10}")
    for chunk in stored:
        assert pattern.search(chunk.text) is None
        assert all(pattern.search(segment) is None for segment in chunk.breadcrumb)


@pytest.mark.parametrize("text", ["2026 annual report", "Introduction"])
def test_non_clause_text_is_checked(text: str) -> None:
    # "2026" has more than three digits, so it is not read as a clause number.
    assert clause_level(text) is None


def test_docling_keeps_text_drawn_over_a_picture() -> None:
    doc = _doc()
    picture = doc.add_picture(prov=_prov(1))
    doc.add_text(label=DocItemLabel.TEXT, text="Stamp over figure", prov=_prov(1), parent=picture)
    texts = [b.text for b in docling_to_parsed(doc, META).blocks]
    assert "Stamp over figure" in texts
