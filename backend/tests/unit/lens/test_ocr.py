"""OCR replies into DocIR, the quality gate and the digit cross-check."""

from __future__ import annotations

import json
import random
import time
import tracemalloc
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from utinix.lens.api import (
    BlockKind,
    DocBlock,
    DocKind,
    DocTable,
    FailureReason,
    IngestionError,
    OcrPage,
    OcrRegion,
    OcrReplyError,
    PageRoute,
    blocks_from_docir,
    cross_check_tables,
    docir_blocks,
    judge_page,
    numbers_in,
    parse_html_table,
    parse_paddleocr_lines,
    parse_paddleocr_vl,
)
from utinix.lens.internal.crosscheck import MAX_PAIRED, MAX_WORK
from utinix.lens.internal.ocr import (
    MAX_REGION_CHARS,
    MAX_TABLE_CHARS,
    MAX_TABLE_COLUMNS,
    MAX_TABLE_ROWS,
    group_lines,
    strip_tags,
)
from utinix.lens.internal.ocr_quality import (
    EMPTY,
    GARBLED,
    LOW_CONFIDENCE,
    REPETITION,
    RUN_TOGETHER,
    SCRIPT_MISMATCH,
    TABLE_SHAPE,
)

REAL_PAGES = (
    Path(__file__).resolve().parents[3]
    / "src"
    / "utinix"
    / "lens"
    / "ocr_lab"
    / "tests"
    / "output"
    / "impl-plan"
)
TABLE_HTML = (
    "<table><tr><td>Slab</td><td>Rate</td></tr>"
    "<tr><td>0-50</td><td>1.95</td></tr><tr><td>51-100</td><td>3.10</td></tr></table>"
)


@contextmanager
def _traced_peak() -> Generator[Callable[[], int]]:
    """Inside the block, the most traced memory held over what was held when it began.

    Tracing may be on already (`PYTHONTRACEMALLOC=1`). The peak is then the process's, so it
    is reset here and measured from where it stood, and tracing is left as it was found."""
    was_tracing = tracemalloc.is_tracing()
    if not was_tracing:
        tracemalloc.start()
    tracemalloc.reset_peak()
    before = tracemalloc.get_traced_memory()[0]
    try:
        yield lambda: tracemalloc.get_traced_memory()[1] - before
    finally:
        if not was_tracing:
            tracemalloc.stop()


def _vl_result(*regions: dict[str, Any], width: int = 1000, height: int = 1400) -> dict[str, Any]:
    """The shape PaddleOCR-VL writes to `*_res.json`, with the keys Lens does not use too."""
    return {
        "input_path": "/data/doc.pdf",
        "page_index": 0,
        "page_count": 3,
        "width": width,
        "height": height,
        "model_settings": {"use_doc_preprocessor": False},
        "parsing_res_list": list(regions),
        "layout_det_res": {"boxes": []},
    }


def _region(label: str, content: str, bbox: Any = (100, 100, 900, 160)) -> dict[str, Any]:
    return {
        "block_label": label,
        "block_content": content,
        "block_bbox": bbox,
        "block_id": 0,
        "block_order": None,
        "group_id": 0,
        "block_quad": None,
    }


# ------------------------------------------------------------------------------ PaddleOCR-VL


def test_a_page_is_read_in_the_reply_order() -> None:
    page = parse_paddleocr_vl(
        _vl_result(
            _region("header", "Tariff Order 2026"),
            _region("paragraph_title", "3. Security deposit"),
            _region("text", "The deposit is refundable."),
            _region("image", ""),
            _region("number", "12"),
        ),
        page=4,
    )
    assert (page.page, page.width, page.height) == (4, 1000, 1400)
    assert [r.label for r in page.regions] == ["header", "paragraph_title", "text", "number"]


def test_labels_become_docir_kinds_and_boxes_become_fractions() -> None:
    page = parse_paddleocr_vl(
        _vl_result(
            _region("doc_title", "Tariff Order", (0, 0, 500, 140)),
            _region("paragraph_title", "3. Deposit"),
            _region("text", "Refundable."),
            _region("table", TABLE_HTML),
            _region("figure_title", "Figure 1: load curve"),
            _region("header", "Gazette"),
            _region("footer", "Page 1"),
            _region("number", "1"),
            _region("some_new_label", "Never dropped."),
        ),
        page=1,
    )
    blocks = docir_blocks(page, PageRoute.OCR_VLM)
    assert [b.kind for b in blocks] == [
        DocKind.TITLE,
        DocKind.HEADING,
        DocKind.PARAGRAPH,
        DocKind.TABLE,
        DocKind.FIGURE,
        DocKind.HEADER,
        DocKind.FOOTER,
        DocKind.FOOTER,
        DocKind.PARAGRAPH,
    ]
    assert blocks[0].bbox == (0.0, 0.0, 0.5, 0.1)
    assert [b.order for b in blocks] == list(range(9))
    assert all(b.source_extractor == "ocr_vlm" and b.page == 1 for b in blocks)
    assert blocks[3].table is not None
    assert blocks[3].text == "Slab Rate 0-50 1.95 51-100 3.10"


def test_ocr_text_reaches_the_pipeline_flat() -> None:
    page = parse_paddleocr_vl(
        _vl_result(
            _region("header", "Gazette"),
            _region("paragraph_title", "3. Security deposit"),
            _region("table", TABLE_HTML),
        ),
        page=2,
    )
    blocks, dropped = blocks_from_docir(docir_blocks(page, PageRoute.OCR_VLM), flat=True)
    assert dropped == 1
    assert [(b.kind, b.text) for b in blocks] == [
        (BlockKind.PARAGRAPH, "3. Security deposit"),
        (BlockKind.TABLE, "Slab: 0-50 | Rate: 1.95"),
        (BlockKind.TABLE, "Slab: 51-100 | Rate: 3.10"),
    ]
    assert all(b.path == () and b.page == 2 for b in blocks)


@pytest.mark.parametrize(
    "result",
    [
        None,
        [],
        {"width": 1000, "height": 1400},
        _vl_result(width=0),
        _vl_result(height=10**9),
        {**_vl_result(), "width": "wide"},
        {**_vl_result(), "width": True},
        {**_vl_result(), "width": 10**400},  # too large for a float: OverflowError, not ValueError
        {**_vl_result(), "height": float("inf")},
        {**_vl_result(), "parsing_res_list": "none"},
        {**_vl_result(), "parsing_res_list": ["text"]},
        _vl_result({"block_label": 7, "block_content": "x"}),
        _vl_result({"block_label": "text", "block_content": 7}),
        _vl_result(_region("text", "x" * (MAX_REGION_CHARS + 1))),
        {**_vl_result(), "parsing_res_list": [_region("text", "x")] * 5001},
    ],
)
def test_a_reply_that_is_not_the_agreed_shape_is_refused(result: Any) -> None:
    with pytest.raises(OcrReplyError) as caught:
        parse_paddleocr_vl(result, page=1)
    assert "ocr reply: bad" in str(caught.value)


def test_how_unsure_the_vision_model_was_travels_with_the_page() -> None:
    result = _vl_result(_region("text", "Dear Sir")) | {"certainty": {"tokens": 200, "unsure": 9}}
    assert parse_paddleocr_vl(result, page=1).unsure == 0.045


@pytest.mark.parametrize(
    "certainty",
    [None, 7, {}, {"tokens": 0, "unsure": 0}, {"tokens": 5, "unsure": 6}, {"tokens": "5"}],
)
def test_a_count_that_makes_no_sense_is_no_count_and_keeps_the_page(certainty: object) -> None:
    result = _vl_result(_region("text", "Dear Sir")) | {"certainty": certainty}
    page = parse_paddleocr_vl(result, page=1)
    assert page.unsure is None  # only the report reads it, so it never costs a page
    assert len(page.regions) == 1


@pytest.mark.parametrize(
    "bbox",
    [
        None,
        [1, 2, 3],
        ["a", 1, 2, 3],
        [5, 5, 5, 9],
        [0, 0, float("nan"), 1],
        [0, 0, 10**400, 9],
        [0, 0, 1e300, 9],  # finite, and further out than any page is wide
        [-1e300, 0, 9, 9],
    ],
)
def test_a_bad_box_loses_the_highlight_and_keeps_the_text(bbox: Any) -> None:
    page = parse_paddleocr_vl(_vl_result(_region("text", "Kept.", bbox)), page=1)
    assert page.regions[0].content == "Kept."
    assert page.regions[0].bbox is None


def test_a_box_outside_the_page_is_clamped() -> None:
    page = parse_paddleocr_vl(_vl_result(_region("text", "Edge.", (-50, 1300, 1200, 1500))), page=1)
    assert docir_blocks(page, PageRoute.OCR_VLM)[0].bbox == (0.0, 1300 / 1400, 1.0, 1.0)


def test_a_label_this_module_does_not_know_is_not_kept() -> None:
    # A label is the reader's own string and `OcrRegion.label` is in the repr (I-1).
    identifier = "1234 5678 9012"
    page = parse_paddleocr_vl(
        _vl_result(
            _region(identifier, "Kept."),
            _region("Consumer No 00123", "Kept too."),
            _region("Vision-Footnote", "A known label, spelled another way."),
            _region("algorithm", "A known text label."),
        ),
        page=1,
    )
    assert [r.label for r in page.regions] == ["text", "text", "vision_footnote", "algorithm"]
    assert not any(digit in repr(page) for digit in ("1234", "5678", "9012", "00123"))
    kinds = [b.kind for b in docir_blocks(page, PageRoute.OCR_VLM)]
    assert kinds == [DocKind.PARAGRAPH, DocKind.PARAGRAPH, DocKind.FIGURE, DocKind.PARAGRAPH]


def test_the_error_never_quotes_the_reply() -> None:
    identifier = "Aadhaar 1234 5678 9012"
    with pytest.raises(OcrReplyError) as caught:
        parse_paddleocr_vl(
            _vl_result({"block_label": [identifier], "block_content": identifier}), page=1
        )
    assert identifier not in str(caught.value)


@pytest.mark.skipif(not REAL_PAGES.is_dir(), reason="the OCR lab's saved pages are not in git")
def test_every_saved_real_page_is_read() -> None:
    files = sorted(REAL_PAGES.glob("*_res.json"))
    assert files
    tables = 0
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        page = parse_paddleocr_vl(raw, page=raw["page_index"] + 1)
        blocks = docir_blocks(page, PageRoute.OCR_VLM)
        assert blocks
        assert judge_page(blocks, language_hints=("en",)).ok
        for block in blocks:
            if block.kind is DocKind.TABLE:
                tables += 1
                assert block.table is not None
    assert tables


# --------------------------------------------------------------------------------- line OCR


def _lines_result() -> dict[str, Any]:
    return {
        "rec_texts": ["refundable on", "3. Security deposit", "The deposit is", "closure.", ""],
        "rec_scores": [0.98, 0.99, 0.97, 0.96, 0.1],
        "rec_boxes": [
            [400, 150, 700, 180],
            [100, 60, 500, 90],  # a heading, set apart from the paragraph below it
            [100, 150, 380, 180],
            [100, 184, 260, 214],
            [0, 0, 1, 1],
        ],
    }


def test_lines_are_put_in_reading_order_and_joined_into_paragraphs() -> None:
    page = parse_paddleocr_lines(_lines_result(), page=1, width=1000, height=1400)
    assert [r.label for r in page.regions] == ["line"] * 4
    paragraphs = group_lines(page)
    assert [p.content for p in paragraphs] == [
        "3. Security deposit",
        "The deposit is refundable on\nclosure.",
    ]
    assert paragraphs[1].bbox == (100, 150, 700, 214)
    assert paragraphs[1].confidence == pytest.approx(0.971, abs=0.01)


def test_line_ocr_becomes_paragraph_blocks_with_confidence() -> None:
    page = parse_paddleocr_lines(_lines_result(), page=3, width=1000, height=1400)
    blocks = docir_blocks(page, PageRoute.OCR_LITE)
    assert [b.kind for b in blocks] == [DocKind.PARAGRAPH, DocKind.PARAGRAPH]
    assert all(b.source_extractor == "ocr_lite" and b.confidence is not None for b in blocks)


def test_polygons_are_used_when_there_are_no_boxes() -> None:
    result = {
        "rec_texts": ["one line"],
        "rec_scores": [0.9],
        "rec_polys": [[[10, 10], [200, 12], [200, 40], [10, 38]]],
    }
    page = parse_paddleocr_lines(result, page=1, width=400, height=400)
    assert page.regions[0].bbox == (10, 10, 200, 40)


def test_lines_without_boxes_keep_the_readers_order() -> None:
    page = parse_paddleocr_lines({"rec_texts": ["b", "a"]}, page=1, width=10, height=10)
    assert [r.content for r in group_lines(page)] == ["b", "a"]


@pytest.mark.parametrize("result", [None, {}, {"rec_texts": "x"}, {"rec_texts": [1]}])
def test_a_bad_line_reply_is_refused(result: Any) -> None:
    with pytest.raises(OcrReplyError):
        parse_paddleocr_lines(result, page=1, width=10, height=10)


def test_a_number_too_large_for_a_float_is_a_bad_value_not_a_crash() -> None:
    huge = 10**400
    with pytest.raises(OcrReplyError):
        parse_paddleocr_lines({"rec_texts": ["a"]}, page=1, width=huge, height=10)
    result = {
        "rec_texts": ["kept", "kept too"],
        "rec_scores": [huge, 0.9],
        "rec_boxes": [[0, 0, huge, 5], [0, 0, 1, 1]],
        "rec_polys": [[[0, 0], [huge, 0], [5, 5]], [[0, 0], [9, 0], [9, 9]]],
    }
    page = parse_paddleocr_lines(result, page=1, width=10, height=10)
    assert [(r.content, r.bbox, r.confidence) for r in page.regions] == [
        ("kept", None, None),
        ("kept too", (0, 0, 1, 1), 0.9),
    ]


def _region_with(**fields: Any) -> OcrRegion:
    values: dict[str, Any] = {
        "label": "line",
        "content": "0-50 1.95 40 3.10",
        "bbox": (10.0, 10.0, 500.0, 40.0),
        "confidence": 0.9,
    }
    return OcrRegion(**{**values, **fields})


NOT_A_REGION: Any = "0-50 1.95 40 3.10"


@pytest.mark.parametrize(
    "page",
    [
        OcrPage(1, 1000, 1000, (_region_with(content=None),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(content=7),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(label=None),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(bbox=(0, 0, 10**400, 5)),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(bbox=(0.0, 0.0, float("nan"), 5.0)),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(bbox=("a", 1, 2, 3)),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(bbox=(1, 2, 3)),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(confidence=1.5),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(confidence=float("nan")),), "e"),
        OcrPage(1, 1000, 1000, (_region_with(confidence="high"),), "e"),
        OcrPage(1, 10**400, 1000, (_region_with(),), "e"),
        OcrPage(1, 1000, 10**400, (_region_with(),), "e"),
        OcrPage(10**70, 1000, 1000, (_region_with(),), "e"),
        OcrPage(1, 1000, 1000, (NOT_A_REGION,), "e"),
    ],
)
def test_a_page_an_adapter_built_wrong_is_a_bad_reply_not_a_crash(page: OcrPage) -> None:
    # No dataclass checks a region's fields: without a check here these are a TypeError, an
    # AttributeError or an OverflowError in whatever divides or joins them first.
    table = DocBlock("t", 1, 0, DocKind.TABLE, "t", (0.0, 0.0, 1.0, 1.0), table=DocTable(rows=ROWS))
    for read in (
        lambda: docir_blocks(page, PageRoute.OCR_LITE),
        lambda: group_lines(page),
        lambda: cross_check_tables([table], page),
    ):
        with pytest.raises(OcrReplyError) as caught:
            read()
        assert "ocr reply: bad" in str(caught.value)
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None


def test_a_page_of_the_most_lines_a_reply_may_hold_is_grouped() -> None:
    # 5,000 lines, 50 to a row, rows a line apart: paragraphs of one row each.
    regions = tuple(
        OcrRegion("line", f"w{i}", (20.0 * column, 40.0 * row, 20.0 * column + 15, 40.0 * row + 12))
        for i, (row, column) in enumerate((i // 50, i % 50) for i in range(5000))
    )
    paragraphs = group_lines(OcrPage(1, 1000, 4000, regions[::-1], "pp-ocrv5"))
    assert len(paragraphs) == 100
    assert paragraphs[0].content == " ".join(f"w{i}" for i in range(50))
    assert sum(len(p.content.split()) for p in paragraphs) == 5000
    stacked = tuple(OcrRegion("line", f"w{i}", (0, 0, 50, 12)) for i in range(5000))
    (one,) = group_lines(OcrPage(1, 1000, 4000, stacked, "pp-ocrv5"))
    assert len(one.content.split()) == 5000


# -------------------------------------------------------------------------------- HTML table


def test_a_plain_table_keeps_its_grid() -> None:
    assert parse_html_table(TABLE_HTML) == DocTable(
        rows=(("Slab", "Rate"), ("0-50", "1.95"), ("51-100", "3.10")), header_rows=1
    )


def test_spans_are_expanded_so_every_value_sits_under_its_header() -> None:
    html = (
        "<table><tr><td colspan='2'>Domestic</td><td rowspan='2'>Fixed</td></tr>"
        "<tr><td>Slab</td><td>Rate</td></tr>"
        "<tr><td>0-50</td><td>1.95</td><td>40</td></tr></table>"
    )
    table = parse_html_table(html)
    assert table is not None
    assert table.rows == (
        ("Domestic", "Domestic", "Fixed"),
        ("Slab", "Rate", "Fixed"),
        ("0-50", "1.95", "40"),
    )
    assert table.header_rows == 2  # a merged first row, then a row with no numbers


def test_th_rows_are_the_header() -> None:
    html = (
        "<table><thead><tr><th>A</th><th>B</th></tr></thead><tr><td>1</td><td>2</td></tr></table>"
    )
    table = parse_html_table(html)
    assert table is not None
    assert table.header_rows == 1


def test_short_rows_are_padded_and_entities_decoded() -> None:
    table = parse_html_table(
        "<table><tr><td>A &amp; B</td><td>C</td></tr><tr><td>1</td></tr></table>"
    )
    assert table is not None
    assert table.rows == (("A & B", "C"), ("1", ""))


def test_a_nested_tables_text_stays_in_its_cell() -> None:
    html = "<table><tr><td>outer <table><tr><td>inner</td></tr></table></td></tr></table>"
    table = parse_html_table(html)
    assert table is not None
    assert table.rows == (("outer inner",),)


def test_the_cells_of_a_nested_table_are_not_run_together() -> None:
    # Without a space between them two inner cells read as one number: `1.953.10`.
    html = (
        "<table><tr><td>Rate<table><tr><td>1.95</td><td>3.10</td></tr>"
        "<tr><th>4.80</th></tr></table>40</td><td>60</td></tr></table>"
    )
    table = parse_html_table(html)
    assert table is not None
    assert table.rows == (("Rate 1.95 3.10 4.80 40", "60"),)


@pytest.mark.parametrize(
    "html",
    [
        "",
        "no table here",
        "<table></table>",
        "<table><tr><td colspan='99999'>x</td></tr>" + "<tr><td>y</td></tr>" * 3 + "</table>",
    ],
)
def test_no_usable_grid_gives_none_or_stays_inside_the_caps(html: str) -> None:
    table = parse_html_table(html)
    assert table is None or len(table.rows[0]) <= MAX_TABLE_COLUMNS


def test_a_hostile_span_cannot_grow_the_grid_past_the_caps() -> None:
    row = "<tr>" + "<td rowspan='512' colspan='512'>x</td>" * 4 + "</tr>"
    table = parse_html_table("<table>" + row * 600 + "</table>")
    assert table is None


def test_an_empty_row_still_uses_up_a_row_of_the_spans_above_it() -> None:
    html = (
        "<table><tr><td rowspan=2>A</td><td rowspan=2>B</td></tr><tr></tr>"
        "<tr><td>C</td><td>D</td></tr><tr></tr></table>"
    )
    table = parse_html_table(html)
    assert table is not None
    # The row that only repeats the header is left out, and the last row is owed nothing.
    assert table.rows == (("A", "B"), ("C", "D"))


def test_spans_that_meet_without_overlapping_keep_every_value_in_its_column() -> None:
    html = (
        "<table><tr><td>a</td><td rowspan=3>b</td><td>h3</td></tr>"
        "<tr><td rowspan=2>c</td><td>x</td></tr><tr><td>y</td></tr>"
        "<tr><td colspan=2>e</td><td>f</td></tr></table>"
    )
    table = parse_html_table(html)
    assert table is not None
    assert table.rows == (("a", "b", "h3"), ("c", "b", "x"), ("c", "b", "y"), ("e", "e", "f"))


@pytest.mark.parametrize(
    "html",
    [
        # `c` spans into the column `b` still holds for two more rows: with either cell
        # given the column, `f` in the last row lands under another column's header.
        "<table><tr><td>a</td><td rowspan=4>b</td><td>h3</td></tr>"
        "<tr><td colspan=2 rowspan=2>c</td><td>x</td></tr><tr><td>y</td></tr>"
        "<tr><td>e</td><td>f</td></tr></table>",
        "<table><tr><td>a</td><td rowspan=2>b</td></tr>"
        "<tr><td colspan=2 rowspan=2>c</td></tr><tr><td>d</td></tr></table>",
        "<table><tr><td>a</td><td rowspan=3>b</td></tr><tr><td colspan=2>c</td></tr>"
        "<tr><td>d</td></tr><tr><td>e</td><td>f</td></tr></table>",
    ],
)
def test_cells_that_overlap_are_not_a_grid(html: str) -> None:
    assert parse_html_table(html) is None
    page = OcrPage(1, 100, 100, (OcrRegion("table", html, (10, 10, 90, 90)),), "e")
    verdict = judge_page(docir_blocks(page, PageRoute.OCR_VLM))
    assert (verdict.ok, verdict.reason) == (False, TABLE_SHAPE)


_SpanCell = tuple[str, int, int]  # text, colspan, rowspan


def _html_table_model(rows: list[list[_SpanCell]]) -> list[tuple[list[str], bool]] | None:
    """The grid the HTML table model gives `rows` (each cell takes the first free slot of its
    row and covers its spans from there), cut to the rows that exist; None where two cells
    claim one slot. A row with no slot filled is not in the grid. With each row, whether it
    has no cell of its own."""
    slots: dict[tuple[int, int], str] = {}
    for y, cells in enumerate(rows):
        x = 0
        for text, colspan, rowspan in cells:
            while (x, y) in slots:
                x += 1
            for dx in range(colspan):
                for dy in range(rowspan):
                    if (x + dx, y + dy) in slots:
                        return None
                    slots[(x + dx, y + dy)] = text
            x += colspan
    inside = [(x, y) for x, y in slots if y < len(rows)]
    width = max((x for x, _ in inside), default=-1) + 1
    filled = {y for _, y in inside}
    return [
        ([slots.get((x, y), "") for x in range(width)], not cells)
        for y, cells in enumerate(rows)
        if y in filled
    ]


def test_random_span_tables_match_the_html_table_model() -> None:
    rng = random.Random(20261224)  # noqa: S311 - a seeded fuzz, nothing secret
    overlapping = 0
    for _ in range(3000):
        names = iter(range(100))
        rows: list[list[_SpanCell]] = [
            [
                (f"c{next(names)}", rng.choice((1, 1, 1, 2, 3)), rng.choice((1, 1, 1, 2, 3, 4)))
                for _ in range(rng.randrange(5))
            ]
            for _ in range(rng.randrange(1, 7))
        ]
        html = "".join(
            "<tr>" + "".join(f"<td colspan={c} rowspan={r}>{t}</td>" for t, c, r in cells)
            for cells in rows
        )
        expected = _html_table_model(rows)
        table = parse_html_table(f"<table>{html}</table>")
        overlapping += expected is None
        if not expected:  # an overlap, or no cell at all
            assert table is None
        else:
            assert table is not None
            # Rows under the header that only repeat it are left out.
            top = body = table.header_rows or len(table.rows)
            while body < len(expected) and expected[body][1]:
                body += 1
            kept = expected[:top] + expected[body:]
            assert [list(row) for row in table.rows] == [row for row, _ in kept]
    assert 500 < overlapping < 1500  # both outcomes are well exercised


ONE_TABLE = "<table><tr><td>Slab</td><td>Rate</td></tr><tr><td>0-50</td><td>1.95</td></tr></table>"
NOTE = "<p>Penalty for late payment 500 rupees</p>"
SECOND_TABLE = "<table><tr><td>Name</td></tr><tr><td>A</td></tr></table>"


@pytest.mark.parametrize(
    "html",
    [
        ONE_TABLE + NOTE + SECOND_TABLE,
        ONE_TABLE + SECOND_TABLE,
        ONE_TABLE + NOTE,
        ONE_TABLE + " 500",
    ],
)
def test_a_second_table_or_text_after_the_table_is_not_a_grid(html: str) -> None:
    # The first table's rows alone would pass the gate, and what follows them would be in
    # the block's text and in no row: indexed nowhere, with no finding.
    assert parse_html_table(html) is None
    page = OcrPage(1, 100, 100, (OcrRegion("table", html, (10, 10, 90, 90)),), "e")
    (block,) = docir_blocks(page, PageRoute.OCR_VLM)
    assert block.table is None
    assert block.text == strip_tags(html)  # nothing is dropped from the text
    verdict = judge_page([block])
    assert (verdict.ok, verdict.reason) == (False, TABLE_SHAPE)


@pytest.mark.parametrize("tail", ["", "\n  ", "<!-- end of table -->", "</div>\n<br>", "&nbsp;"])
def test_whitespace_and_comments_after_the_table_are_nothing(tail: str) -> None:
    table = parse_html_table(ONE_TABLE + tail)
    assert table is not None
    assert table.rows == (("Slab", "Rate"), ("0-50", "1.95"))


@pytest.mark.parametrize("span", ["0", "513", "9" * 5000, "-1", "+2", "2.0", "2px", "", "\u0968"])
def test_a_span_this_reader_cannot_follow_is_not_guessed_at(span: str) -> None:
    # Guessed at, it would put the values after it under another column's header.
    html = f"<table><tr><td rowspan='{span}'>a</td><td>b</td></tr><tr><td>c</td></tr></table>"
    assert parse_html_table(html) is None


def test_a_plain_span_is_read_however_it_is_padded() -> None:
    html = "<table><tr><td rowspan=' 02 '>a</td><td>b</td></tr><tr><td>c</td></tr></table>"
    table = parse_html_table(html)
    assert table is not None
    assert table.rows == (("a", "b"), ("a", "c"))


def test_a_rowspan_does_not_leave_its_row_group() -> None:
    row = "<tr><th rowspan={}>Slab</th><th>Rate</th></tr>"
    body = "<tbody><tr><td>0-50</td><td>1.95</td></tr></tbody></table>"
    assert parse_html_table("<table><thead>" + row.format(3) + "</thead>" + body) is None
    table = parse_html_table("<table><thead>" + row.format(1) + "</thead>" + body)
    assert table is not None
    assert (table.rows, table.header_rows) == ((("Slab", "Rate"), ("0-50", "1.95")), 1)


@pytest.mark.parametrize(
    "html",
    [
        # Never closed, then a second one; a second one between the rows of the first.
        ONE_TABLE.removesuffix("</table>") + SECOND_TABLE,
        ONE_TABLE.replace("</tr><tr>", "</tr>" + SECOND_TABLE + "<tr>"),
        ONE_TABLE.replace("<table>", "<table><caption>Domestic supply</caption>"),
        ONE_TABLE.replace("</tr><tr>", "</tr>from 1 April<tr>"),
        "Domestic supply" + ONE_TABLE,
    ],
)
def test_text_that_no_cell_holds_is_not_lost_from_a_grid(html: str) -> None:
    assert parse_html_table(html) is None
    page = OcrPage(1, 100, 100, (OcrRegion("table", html, (10, 10, 90, 90)),), "e")
    assert judge_page(docir_blocks(page, PageRoute.OCR_VLM)).reason == TABLE_SHAPE


@pytest.mark.parametrize(
    "html", [f"```html\n{ONE_TABLE}\n```", ONE_TABLE + "<|end|>", ONE_TABLE + "\n---"]
)
def test_what_a_reply_wraps_a_table_in_is_not_text_of_the_page(html: str) -> None:
    assert parse_html_table(html) == parse_html_table(ONE_TABLE)


@pytest.mark.parametrize(
    ("cell", "text"),
    [
        ("<div>4</div><div>5</div>", "4 5"),
        ("<p>1.95</p><p>3.10</p>", "1.95 3.10"),
        ("<ul><li>1.95</li><li>3.10</li></ul>", "1.95 3.10"),
        ("1<b>.</b>95<sup>*</sup>", "1.95*"),
    ],
)
def test_block_tags_in_a_cell_keep_its_values_apart(cell: str, text: str) -> None:
    table = parse_html_table(f"<table><tr><td>Rate</td></tr><tr><td>{cell}</td></tr></table>")
    assert table is not None
    assert table.rows[1] == (text,)


def test_a_small_reply_cannot_buy_a_large_grid_with_spans() -> None:
    html = "<table><th colspan=512>ABCDEFGHI<tr><td colspan=512 rowspan=389>1" + "<tr>" * 388
    assert parse_html_table(html) is None


def test_the_tables_of_a_page_share_one_allowance_of_rows() -> None:
    html = "<table>" + "<tr><td>1</td><td>2</td></tr>" * (MAX_TABLE_ROWS // 2 + 1) + "</table>"
    page = OcrPage(1, 100, 100, (OcrRegion("table", html),) * 3, "e")
    blocks = docir_blocks(page, PageRoute.OCR_VLM)
    assert [b.table is not None for b in blocks] == [True, False, False]


def test_a_table_whose_cells_look_like_tags_is_not_dropped() -> None:
    html = "<table><tr><td><1></td><td><2></td></tr></table>"
    page = OcrPage(1, 100, 100, (OcrRegion("table", html),), "e")
    (block,) = docir_blocks(page, PageRoute.OCR_VLM)
    assert (block.text, block.table is not None) == ("<1> <2>", True)


def test_a_long_document_of_ordinary_tables_is_not_summed() -> None:
    # Long stacked headers over short values render many times what they take to write.
    header = "".join(f"<th>{'Category of consumer and supply ' * 2}{n}</th>" for n in range(6))
    body = "<tr>" + "<td>Yes</td>" * 6 + "</tr>"
    html = f"<table>{f'<tr>{header}</tr>' * 3}{body * 30}</table>"
    blocks: list[DocBlock] = []
    for number in range(1, 201):
        page = OcrPage(number, 100, 100, (OcrRegion("table", html),), "e")
        blocks.extend(docir_blocks(page, PageRoute.OCR_VLM, start_order=len(blocks)))
    lines, _ = blocks_from_docir(blocks, flat=True)
    assert len(lines) == 200 * 30


@pytest.mark.parametrize("cell", ["th", "td"])
def test_a_row_of_cells_carried_down_from_the_header_is_header_too(cell: str) -> None:
    # An empty `<tr>` under `rowspan=2` header cells repeats them: as a body row it would be
    # indexed as data, `Slab: Slab | Rate: Rate`.
    html = (
        f"<table><tr><{cell} rowspan=2>Slab</{cell}><{cell} rowspan=2>Rate</{cell}></tr><tr></tr>"
        "<tr><td>0-50</td><td>1.95</td></tr></table>"
    )
    table = parse_html_table(html)
    assert table is not None
    assert table.rows == (("Slab", "Rate"), ("0-50", "1.95"))
    assert table.header_rows == 1
    page = OcrPage(1, 100, 100, (OcrRegion("table", html, (10, 10, 90, 90)),), "e")
    blocks, _ = blocks_from_docir(docir_blocks(page, PageRoute.OCR_VLM), flat=True)
    assert [b.text for b in blocks] == ["Slab: 0-50 | Rate: 1.95"]


def test_a_row_carried_down_from_a_body_row_is_a_body_row() -> None:
    html = (
        "<table><tr><th>Slab</th><th>Rate</th></tr>"
        "<tr><td rowspan=2>0-50</td><td rowspan=2>1.95</td></tr><tr></tr></table>"
    )
    table = parse_html_table(html)
    assert table is not None
    assert (len(table.rows), table.header_rows) == (3, 1)


@pytest.mark.parametrize(
    "html",
    [
        "<table><tr><td>Slab 0-50</td><td>1.95</td></tr></table>",
        "<table><tr><th>Slab 0-50</th><th>1.95</th></tr></table>",
        "<table><tr><th>Slab</th><th>Rate</th></tr><tr><th>Slab 0-50</th><th>1.95</th></tr>",
        "<table><thead><tr><td>Slab</td><td>Rate</td></tr><tr><td>Slab 0-50</td><td>1.95</td></tr>",
    ],
)
def test_a_table_that_is_all_header_keeps_its_text(html: str) -> None:
    table = parse_html_table(html)
    assert table is not None
    assert table.header_rows == 0  # no row is left to be a body, so no row is a header
    page = OcrPage(1, 100, 100, (OcrRegion("table", html, (10, 10, 90, 90)),), "e")
    vlm = docir_blocks(page, PageRoute.OCR_VLM)
    assert judge_page(vlm).ok
    blocks, _ = blocks_from_docir(vlm, flat=True)
    assert blocks
    assert blocks[-1].text == "column_1: Slab 0-50 | column_2: 1.95"
    assert all(b.kind is BlockKind.TABLE for b in blocks)


def test_a_long_run_of_header_rows_is_cut_and_the_rest_are_body() -> None:
    head = "".join(f"<tr><th>h{i}</th></tr>" for i in range(40))
    table = parse_html_table(f"<table>{head}<tr><td>1.95</td></tr></table>")
    assert table is not None
    assert (len(table.rows), table.header_rows) == (41, 3)


SPAN_BOMB = (
    "<table><tr><th colspan=511 rowspan=512>"
    + "9" * 5000
    + "</th><th>h</th></tr>"
    + "<tr><td>1</td></tr>" * 389
    + "</table>"
)  # 12 KB that describes a grid of a gigabyte


def test_a_span_cannot_multiply_a_cells_text_past_the_cap() -> None:
    assert len(SPAN_BOMB) < 16 * 1024
    assert parse_html_table(SPAN_BOMB) is None
    page = OcrPage(1, 100, 100, (OcrRegion("table", SPAN_BOMB, (10, 10, 90, 90)),), "e")
    verdict = judge_page(docir_blocks(page, PageRoute.OCR_VLM))
    assert (verdict.ok, verdict.reason) == (False, TABLE_SHAPE)


def test_the_tables_of_a_page_share_one_expansion_budget() -> None:
    # Each grid is a quarter of the budget, text and cells: four fit, the fifth does not.
    html = "<table><tr><td colspan=64>" + "x" * 16_000 + "</td></tr></table>"
    table = parse_html_table(html)
    assert table is not None
    size = sum(len(cell) + 1 for row in table.rows for cell in row)
    assert MAX_TABLE_CHARS // 5 < size <= MAX_TABLE_CHARS // 4
    page = OcrPage(1, 100, 100, (OcrRegion("table", html),) * 6, "e")
    blocks = docir_blocks(page, PageRoute.OCR_VLM)
    assert [b.table is not None for b in blocks] == [True, True, True, True, False, False]
    assert judge_page(blocks).reason == TABLE_SHAPE


def test_the_tables_of_a_page_share_one_rendering_limit() -> None:
    # Each table renders a megabyte (its 2,040 character header on 512 rows) and is within
    # what one table alone may render. Two on a page are past what the page may.
    html = "<table><tr><th>" + "H" * 2040 + "<tr><td rowspan=512>1" + "<tr>" * 511
    one = OcrPage(1, 100, 100, (OcrRegion("table", html),), "e")
    blocks, _ = blocks_from_docir(docir_blocks(one, PageRoute.OCR_VLM), flat=True)
    assert len(blocks) == 512
    two = OcrPage(1, 100, 100, (OcrRegion("table", html),) * 2, "e")
    vlm = docir_blocks(two, PageRoute.OCR_VLM)
    assert all(block.table is not None for block in vlm)
    with pytest.raises(IngestionError) as caught:
        blocks_from_docir(vlm, flat=True)
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "table_output_too_large"


def test_tags_are_stripped_in_one_pass() -> None:
    assert strip_tags(TABLE_HTML) == "Slab Rate 0-50 1.95 51-100 3.10"
    assert strip_tags("<td colspan='2'\n class=\"x\">a</td ><br/>b") == "a b"
    assert strip_tags("Load < 50 kW</td><td>1.95") == "Load < 50 kW 1.95"  # not a tag: kept
    # A run of `<` with no `>` was scanned again from each one: a second a megabyte.
    started = time.perf_counter()
    assert strip_tags("<" * (4 * 1024 * 1024)) == "<" * (4 * 1024 * 1024)
    assert strip_tags(("<" + "a" * 2001) * 2000 + ">").endswith("a>")  # too long for a tag
    assert time.perf_counter() - started < 1.0


def test_markup_is_never_kept_as_text() -> None:
    page = OcrPage(
        1,
        100,
        100,
        (OcrRegion("table", "<table><tr><td><script>alert(1)</script>x</td></tr></table>"),),
        "e",
    )
    block = docir_blocks(page, PageRoute.OCR_VLM)[0]
    assert "<" not in block.text


# ------------------------------------------------------------------------------ quality gate


def _para(text: str, confidence: float | None = None) -> DocBlock:
    return DocBlock("b", 1, 0, DocKind.PARAGRAPH, text, confidence=confidence)


GOOD = "The security deposit is refundable on closure of the connection after dues are settled."


def test_a_clean_page_passes() -> None:
    verdict = judge_page([_para(GOOD, 0.97)], language_hints=("hi", "en"))
    assert verdict.ok
    assert verdict.reason == ""
    assert verdict.score == pytest.approx(0.97)


def test_an_empty_page_is_reported_as_empty_not_failed() -> None:
    verdict = judge_page([DocBlock("h", 1, 0, DocKind.HEADER, "Gazette")])
    assert verdict.ok
    assert verdict.empty
    assert verdict.reason == EMPTY


@pytest.mark.parametrize(
    ("blocks", "hints", "reason"),
    [
        ([_para(GOOD, 0.55)], (), LOW_CONFIDENCE),
        ([_para("clear text \ufffd\ufffd\ufffd\ufffd\ufffd\ufffd " * 6)], (), GARBLED),
        (
            [_para("விநியோக கட்டணம் மற்றும் பாதுகாப்பு வைப்புத்தொகை விவரங்கள் " * 3)],
            ("hi", "en"),
            SCRIPT_MISMATCH,
        ),
        ([_para("\n".join(["The licensee shall refund the deposit."] * 9))], (), REPETITION),
        ([_para("refund " * 80)], (), REPETITION),
        (
            [_para(GOOD), DocBlock("t", 1, 1, DocKind.TABLE, "Slab Rate 0-50 1.95")],
            (),
            TABLE_SHAPE,
        ),
    ],
)
def test_each_failure_mode_is_named(
    blocks: list[DocBlock], hints: tuple[str, ...], reason: str
) -> None:
    verdict = judge_page(blocks, language_hints=hints)
    assert not verdict.ok
    assert verdict.reason == reason


def test_hindi_with_english_passes_when_both_are_expected() -> None:
    text = "विद्युत आपूर्ति संहिता के अनुसार security deposit वापसी योग्य है और देय राशि समायोजित होगी।"
    assert judge_page([_para(text)], language_hints=("hi", "en")).ok


def test_no_language_hint_means_no_script_expectation() -> None:
    assert judge_page([_para("விநியோக கட்டணம் மற்றும் பாதுகாப்பு வைப்புத்தொகை விவரங்கள் " * 3)]).ok


def test_a_table_of_repeated_values_is_not_repetition() -> None:
    table = DocTable(rows=(("Area", "Applies"), *((f"Zone {i}", "Yes") for i in range(80))))
    block = DocBlock("t", 1, 0, DocKind.TABLE, "Yes " * 80, table=table)
    assert judge_page([block]).ok


# ------------------------------------------------------------------------------- cross-check


def test_numbers_are_folded_to_one_spelling() -> None:
    assert numbers_in("Rs 1,87,000 and 187,000 and \u0967,\u096e\u096d,\u0966\u0966\u0966") == {
        "187000": 3
    }
    assert numbers_in("rate 1.95 and 1.950; consumer 00123") == {
        "1.95": 1,
        "1.950": 1,
        "00123": 1,
    }
    assert numbers_in("no digits here") == {}


def _vlm_table(*rows: tuple[str, ...]) -> DocBlock:
    return DocBlock(
        "p1-ocr_vlm-0",
        1,
        0,
        DocKind.TABLE,
        "t",
        (0.1, 0.2, 0.9, 0.6),
        table=DocTable(rows=(("Slab", "Rate", "Fixed"), *rows)),
    )


def _lite(*lines: tuple[str, tuple[float, float, float, float]]) -> OcrPage:
    return OcrPage(1, 1000, 1000, tuple(OcrRegion("line", t, b) for t, b in lines), "pp-ocrv5")


ROWS = (("0-50", "1.95", "40"), ("51-100", "3.10", "60"), ("101-200", "4.80", "85"))
LITE_LINES = (
    ("Slab Rate Fixed", (120, 220, 880, 250)),
    ("0-50 1.95 40", (120, 260, 880, 290)),
    ("51-100 3.10 60", (120, 300, 880, 330)),
    ("101-200 4.80 85", (120, 340, 880, 370)),
    ("Order No. 4521 dated 2026", (120, 800, 880, 830)),  # outside the table's box
)


def test_two_readers_that_agree_pass() -> None:
    (check,) = cross_check_tables([_vlm_table(*ROWS)], _lite(*LITE_LINES))
    assert check.checked
    assert not check.mismatch
    assert (check.missing, check.extra) == (0, 0)


def test_a_seeded_wrong_digit_is_caught() -> None:
    wrong = (ROWS[0], ("51-100", "3.70", "60"), ROWS[2])
    (check,) = cross_check_tables([_vlm_table(*wrong)], _lite(*LITE_LINES))
    assert check.checked
    assert check.mismatch
    assert (check.missing, check.extra) == (1, 1)


def test_a_finding_never_holds_a_digit() -> None:
    wrong = (ROWS[0], ("51-100", "3.70", "60"), ROWS[2])
    (check,) = cross_check_tables([_vlm_table(*wrong)], _lite(*LITE_LINES))
    assert "3.70" not in repr(check)
    assert "3.10" not in repr(check)


def _without(lines: tuple[tuple[str, Any], ...], old: str, new: str = "") -> Any:
    return tuple((" ".join(text.replace(old, new).split()), box) for text, box in lines)


SMALL = ROWS[:2]  # eight numbers: one in ten rounds up to one
SMALL_LINES = LITE_LINES[:3]


def test_a_number_line_ocr_dropped_from_a_small_table_is_not_a_mismatch() -> None:
    lines = _without(SMALL_LINES, "60")
    (check,) = cross_check_tables([_vlm_table(*SMALL)], _lite(*lines))
    assert check.checked
    assert (check.numbers, check.missing, check.extra, check.substitutions) == (8, 1, 0, 0)
    assert not check.mismatch


def test_a_dropped_number_and_a_stray_one_that_are_not_twins_are_not_a_mismatch() -> None:
    lines = _without(SMALL_LINES, "60", "4521")  # another length: not a misreading of 60
    (check,) = cross_check_tables([_vlm_table(*SMALL)], _lite(*lines))
    assert (check.missing, check.extra, check.substitutions) == (1, 1, 0)
    assert not check.mismatch


def test_a_misread_digit_is_caught_in_a_small_table() -> None:
    lines = _without(SMALL_LINES, "3.10", "8.10")
    (check,) = cross_check_tables([_vlm_table(*SMALL)], _lite(*lines))
    assert (check.missing, check.extra, check.substitutions) == (1, 1, 1)
    assert check.mismatch


@pytest.mark.parametrize(
    ("in_table", "in_lines", "twins"),
    [
        ("3.10", "3.70", 1),
        ("100", "108", 1),
        ("12.50", "12.05", 1),  # two digits of four
        ("1250", "1205", 1),  # the same with no decimal point
        ("60", "65", 0),  # any two two-digit numbers are a character or two apart
        ("7", "1", 0),
        ("1.5", "1.8", 0),  # two digits
        ("3.10", "3.01", 0),  # two digits of three: no more one number than another
        ("100", "118", 0),
        ("12.50", "21.05", 0),
    ],
)
def test_a_substitution_needs_three_digits_and_half_of_them_alike(
    in_table: str, in_lines: str, twins: int
) -> None:
    agreed = ("1001", "2002", "3003", "4004", "5005", "6006", "7007")
    block = _vlm_table(*((number, "x", "y") for number in (*agreed, in_table)))
    lines = tuple(
        (number, (120.0, 210.0 + 9 * i, 880.0, 218.0 + 9 * i))
        for i, number in enumerate((*agreed, in_lines))
    )
    (check,) = cross_check_tables([block], _lite(*lines))
    assert (check.numbers, check.missing, check.extra) == (8, 1, 1)
    assert check.substitutions == twins
    # One number each way is within the count rule, so only a substitution stops the page.
    assert check.mismatch is bool(twins)


def test_short_numbers_are_still_counted() -> None:
    rows = tuple((str(10 + i), str(40 + i), str(70 + i)) for i in range(4))
    lines = tuple(
        (" ".join(str(int(n) + 4) for n in row), (120.0, 210.0 + 9 * i, 880.0, 218.0 + 9 * i))
        for i, row in enumerate(rows)
    )
    (check,) = cross_check_tables([_vlm_table(*rows)], _lite(*lines))
    assert (check.numbers, check.missing, check.extra, check.substitutions) == (12, 12, 12, 0)
    assert check.mismatch  # more than a tenth of the table is on one side only


def test_a_misread_digit_is_caught_in_a_large_table() -> None:
    # 120 numbers: twelve may be missing, and one substituted digit is still a mismatch.
    rows = tuple((f"{1000 + i}", f"{2000 + i}.50", f"{3000 + i}") for i in range(40))
    lines = tuple(
        (" ".join(row), (120.0, 205.0 + 9 * i, 880.0, 213.0 + 9 * i)) for i, row in enumerate(rows)
    )
    (agree,) = cross_check_tables([_vlm_table(*rows)], _lite(*lines))
    assert (agree.numbers, agree.mismatch) == (120, False)
    (dropped,) = cross_check_tables([_vlm_table(*rows)], _lite(*lines[:36]))
    assert (dropped.missing, dropped.extra, dropped.mismatch) == (12, 0, False)
    wrong = (*rows[:7], ("1007", "2007.80", "3007"), *rows[8:])
    (check,) = cross_check_tables([_vlm_table(*wrong)], _lite(*lines))
    assert (check.missing, check.extra, check.substitutions) == (1, 1, 1)
    assert check.mismatch


def test_many_numbers_only_one_reader_has_are_a_mismatch() -> None:
    lines = _without(_without(_without(LITE_LINES, "40"), "60"), "85")
    (check,) = cross_check_tables([_vlm_table(*ROWS)], _lite(*lines))
    assert (check.numbers, check.missing, check.extra, check.substitutions) == (12, 3, 0, 0)
    assert check.mismatch


def test_a_spanned_cell_is_compared_once_however_often_the_grid_repeats_it() -> None:
    # 40,000 cells of one 2,000 character text: joined end to end they are 80 MB.
    note = "Order 4521 of 2026 " + "n" * 2000
    row = (note,) * 199 + ("1.95 3.10 4.80",)
    block = DocBlock(
        "p1-ocr_vlm-0", 1, 0, DocKind.TABLE, "t", (0.1, 0.2, 0.9, 0.6), table=DocTable((row,) * 200)
    )
    lite = _lite(("4521 2026 1.95 3.70 4.80", (120, 260, 880, 290)))
    with _traced_peak() as peak:
        (check,) = cross_check_tables([block], lite)
        assert peak() < 4 * 1024 * 1024
    assert (check.numbers, check.missing, check.extra, check.substitutions) == (5, 1, 1, 1)
    assert check.mismatch


def test_the_search_for_substitutions_is_bounded() -> None:
    # 5,000 numbers a side, all one length and none a twin of another: 25 million pairs.
    table = tuple((f"1{i:04d}0000",) for i in range(5000))
    block = DocBlock(
        "p1-ocr_vlm-0", 1, 0, DocKind.TABLE, "t", (0.1, 0.2, 0.9, 0.6), table=DocTable(table)
    )
    lite = _lite(*((f"2{i:04d}5555", (120.0, 300.0, 880.0, 330.0)) for i in range(5000)))
    assert MAX_PAIRED * MAX_PAIRED * 10 > MAX_WORK
    (check,) = cross_check_tables([block], lite)
    assert check.unfinished
    assert check.mismatch  # a table nobody finished comparing is not an agreed table
    assert "5555" not in repr(check)


def test_a_page_with_more_to_compare_than_the_budget_is_not_passed() -> None:
    numbers = " ".join(str(1_000_000 + i) for i in range(3000))
    tables = [
        DocBlock(f"t{i}", 1, i, DocKind.TABLE, numbers, (0.0, 0.0, 1.0, 1.0)) for i in range(40)
    ]
    lite = _lite(*((numbers, (10.0, 10.0, 990.0, 990.0)) for _ in range(40)))
    checks = cross_check_tables(tables, lite)
    assert (checks[0].checked, checks[0].mismatch) == (True, False)
    assert checks[-1].unfinished
    assert checks[-1].mismatch
    few = DocBlock("few", 1, 99, DocKind.TABLE, "1 2", (0.0, 0.0, 1.0, 1.0))
    (unchecked,) = cross_check_tables([*tables, few], lite)[-1:]
    assert (unchecked.checked, unchecked.unfinished, unchecked.mismatch) == (False, False, False)


def test_too_little_to_compare_is_unchecked_not_a_mismatch() -> None:
    small = DocBlock(
        "t", 1, 0, DocKind.TABLE, "t", (0.1, 0.2, 0.9, 0.6), table=DocTable(rows=(("A", "1"),))
    )
    unplaced = DocBlock("u", 1, 1, DocKind.TABLE, "t", table=DocTable(rows=ROWS))
    nothing_inside = _lite(("Order 4521", (120, 800, 880, 830)))
    checks = cross_check_tables([small, unplaced, _vlm_table(*ROWS)], nothing_inside)
    assert [c.checked for c in checks] == [False, False, False]
    assert not any(c.mismatch for c in checks)


def test_only_tables_are_checked() -> None:
    assert cross_check_tables([_para("Rate 1.95 for 2026")], _lite(*LITE_LINES)) == ()


# ------------------------------------------------- failures seen on real pages (two-lane run)
def _lines(*lines: str, confidence: float | None = None) -> list[DocBlock]:
    return [
        DocBlock(f"b{n}", 1, n, DocKind.PARAGRAPH, line, confidence=confidence)
        for n, line in enumerate(lines)
    ]


def test_a_model_stuck_on_a_cycle_of_short_lines_is_repetition() -> None:
    # A clock face on a cover page: "I II III IV V" to the token limit, one numeral a line.
    # No line is long and no word has half the page, so neither older check saw it.
    loop = "\n".join(["I", "II", "III", "IV", "V"] * 60)
    assert judge_page(_lines("Standards of Business Conduct", loop)).reason == REPETITION


def test_a_cycle_inside_one_line_is_repetition() -> None:
    assert judge_page(_lines("the fee is due and " * 12)).reason == REPETITION


@pytest.mark.parametrize(
    "text",
    [
        "\n".join(["Yes", "No"] * 7),  # a short form: too few times to be a loop
        "\n".join(["0"] * 200),  # a column of zeros: no letters, so not a stuck reader
        "\n".join(f"{n} Yes No" for n in range(100)),  # numbered rows differ
    ],
)
def test_what_real_pages_repeat_is_not_a_cycle(text: str) -> None:
    assert judge_page(_lines(text)).ok


def test_words_run_together_fail_though_the_reader_is_sure_of_them() -> None:
    # Line OCR of a small serif page: 0.91 confidence, unusable for search or a quote.
    verdict = judge_page(
        _lines(
            "The Code of Conductoutlinesexpectedbehaviorsforall employees.",
            "will conduct its business fairly,impartially,inanethicalandpropermanner,",
            "suppliers, communities and amongemployeeThehighestandardsoficalbusiness",
            "followingallrequirementsforprotectingcompanyinformationandensuringthat",
            confidence=0.91,
        )
    )
    assert (verdict.ok, verdict.reason) == (False, RUN_TOGETHER)


@pytest.mark.parametrize(
    "text",
    [
        "The non-discrimination and telecommunications responsibilities of each licensee are "
        "set out in the internationalization annexure to these regulations. " * 2,
        "See https://www.example.org/regulations/electricity-supply-code/2026/amendment for "
        "the text of the amendment, which applies from the first billing cycle after it. " * 2,
        "Dampfschifffahrtselektrizitaetenhauptbetriebswerk",  # one long word on a short page
        "\u0935\u093f\u0926\u094d\u092f\u0941\u0924 " * 40,
    ],
)
def test_long_words_in_ordinary_text_are_not_run_together(text: str) -> None:
    assert judge_page(_lines(text)).reason != RUN_TOGETHER
