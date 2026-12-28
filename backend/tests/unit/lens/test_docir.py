"""DocIR: the intermediate format, its strict codec, and the way into the pipeline's model."""

# The parametrised mutations below edit an untyped JSON object on purpose: that is the input
# the codec must refuse. Typing each lambda would say nothing true about it.
# pyright: reportUnknownLambdaType=false, reportUnknownMemberType=false
# pyright: reportUnknownArgumentType=false

from __future__ import annotations

import copy
import json
import random
import tracemalloc
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from utinix.lens.api import (
    Block,
    BlockKind,
    DocBlock,
    DocIR,
    DocKind,
    DocPage,
    DocTable,
    DocumentMeta,
    ExtractorRun,
    FailureReason,
    IngestionError,
    PageFacts,
    PageRoute,
    ParsedDocument,
    WireError,
    blocks_from_docir,
    docir_from_parsed,
    docir_from_wire,
    docir_to_wire,
)
from utinix.lens.internal.docir import table_lines, table_size
from utinix.lens.internal.model import Box

SHA = "a" * 64
IDENTIFIER = "Aadhaar 1234 5678 9012"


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


def _document() -> DocIR:
    table = DocTable(rows=(("Slab", "Rate"), ("0-50", "1.95"), ("51-100", "3.10")), header_rows=1)
    return DocIR(
        doc_id="doc-1",
        sha256=SHA,
        mime="application/pdf",
        page_count=2,
        language_hints=("hi", "en"),
        extractor_runs=(
            ExtractorRun("pdfium"),
            ExtractorRun("paddleocr-vl-1.8", "1.8", PageRoute.OCR_VLM, (2,)),
        ),
        pages=(DocPage(1), DocPage(2, 1650, 2340, PageRoute.OCR_VLM, 0.93)),
        blocks=(
            DocBlock("b0", 1, 0, DocKind.HEADER, "Tariff Order 2026", (0.1, 0.02, 0.9, 0.05)),
            DocBlock("b1", 1, 1, DocKind.HEADING, "3. Security deposit", path=("3",)),
            DocBlock(
                "b2", 1, 2, DocKind.PARAGRAPH, IDENTIFIER, (0.1, 0.2, 0.9, 0.3), 0.97, "pdfium"
            ),
            DocBlock("b3", 2, 3, DocKind.TABLE, "Slab Rate", (0.1, 0.1, 0.9, 0.5), table=table),
            DocBlock("b4", 2, 4, DocKind.FOOTER, "Page 2"),
        ),
    )


def test_round_trip_through_json_is_lossless() -> None:
    document = _document()
    wire = json.loads(json.dumps(docir_to_wire(document)))
    assert docir_from_wire(wire) == document


def test_text_never_appears_in_a_repr() -> None:
    assert IDENTIFIER not in repr(_document())
    assert "1.95" not in repr(_document())


@pytest.mark.parametrize(
    "mutate",
    [
        lambda w: w.update(v=2),
        lambda w: w.update(v=True),
        lambda w: w.update(extra=1),
        lambda w: w.pop("pages"),
        lambda w: w.update(sha256="A" * 64),
        lambda w: w.update(mime="not a type"),
        lambda w: w.update(page_count=-1),
        lambda w: w.update(page_count=True),
        lambda w: w.update(language_hints=["hindi"]),
        lambda w: w["blocks"][0].update(kind="sidebar"),
        lambda w: w["blocks"][0].update(bbox=[0.1, 0.2, 1.5, 0.3]),
        lambda w: w["blocks"][0].update(bbox=[0.1, 0.2, 0.3]),
        lambda w: w["blocks"][0].update(bbox=[0.9, 0.2, 0.1, 0.3]),
        lambda w: w["blocks"][0].update(confidence=1.2),
        lambda w: w["blocks"][0].update(text=5),
        lambda w: w["blocks"][0].update(id="has space"),
        lambda w: w["blocks"][0].update(unknown=1),
        lambda w: w["blocks"][1].update(order=0),
        lambda w: w["blocks"][1].update(id="b0"),
        lambda w: w["blocks"][3]["table"].update(rows=[["a", "b"], ["c"]]),
        lambda w: w["blocks"][3]["table"].update(header_rows=9),
        lambda w: w["blocks"][2].update(table={"rows": [["a"]], "header_rows": 0}),
        lambda w: w["pages"][0].update(route="guess"),
        lambda w: w["pages"][0].update(quality_score=float("nan")),
        lambda w: w["pages"][0].update(width=10**400),  # too large for a float
        lambda w: w["pages"][0].update(height=float("inf")),
        lambda w: w["blocks"][0].update(confidence=10**400),
        lambda w: w["blocks"][0].update(bbox=[0, 0, 10**400, 1]),
        lambda w: w["pages"][1].update(index=1),
        lambda w: w["extractor_runs"][0].update(pages=[0]),
        lambda w: w.update(blocks="none"),
    ],
)
def test_a_malformed_document_is_refused(mutate: Any) -> None:
    wire = copy.deepcopy(docir_to_wire(_document()))
    mutate(wire)
    with pytest.raises(WireError) as caught:
        docir_from_wire(wire)
    assert IDENTIFIER not in str(caught.value)


def _chain(error: BaseException) -> Iterator[BaseException]:
    """`error` and every exception reachable from it as a cause or a context."""
    seen: list[BaseException] = []
    pending: list[BaseException | None] = [error]
    while pending:
        current = pending.pop()
        if current is None or any(current is other for other in seen):
            continue
        seen.append(current)
        pending += [current.__cause__, current.__context__]
    return iter(seen)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda w: w["blocks"][0].update(kind=IDENTIFIER),
        lambda w: w["pages"][0].update(route=IDENTIFIER),
        lambda w: w["extractor_runs"][0].update(route=IDENTIFIER),
        lambda w: w["extractor_runs"][0].update(extractor=IDENTIFIER),
        lambda w: w["blocks"][0].update(id=IDENTIFIER),
        lambda w: w["blocks"][1].update(order=0, text=IDENTIFIER),
        lambda w: w["blocks"][3]["table"].update(rows=[[IDENTIFIER, "b"], ["c"]]),
        lambda w: w.update(mime=IDENTIFIER),
        lambda w: w.update(language_hints=[IDENTIFIER]),
    ],
)
def test_no_exception_behind_a_refusal_quotes_the_wire(mutate: Any) -> None:
    wire = copy.deepcopy(docir_to_wire(_document()))
    mutate(wire)
    with pytest.raises(WireError) as caught:
        docir_from_wire(wire)
    for error in _chain(caught.value):
        assert IDENTIFIER not in str(error)
        assert IDENTIFIER not in repr(error)


def test_a_non_object_is_refused() -> None:
    with pytest.raises(WireError):
        docir_from_wire([1, 2])


def test_running_lines_are_dropped_and_counted() -> None:
    blocks, dropped = blocks_from_docir(_document().blocks)
    assert dropped == 2
    assert [b.kind for b in blocks] == [
        BlockKind.HEADING,
        BlockKind.PARAGRAPH,
        BlockKind.TABLE,
        BlockKind.TABLE,
    ]


def test_a_table_becomes_one_block_per_row_with_its_headers() -> None:
    blocks, _ = blocks_from_docir(_document().blocks)
    rows = [b for b in blocks if b.kind is BlockKind.TABLE]
    assert [b.text for b in rows] == ["Slab: 0-50 | Rate: 1.95", "Slab: 51-100 | Rate: 3.10"]
    assert all(b.page == 2 and b.boxes == (Box(2, 0.1, 0.1, 0.9, 0.5),) for b in rows)


def test_stacked_header_rows_join_into_one_label() -> None:
    table = DocTable(
        rows=(("Domestic", "Domestic"), ("Slab", "Rate"), ("0-50", "1.95")), header_rows=2
    )
    blocks, _ = blocks_from_docir([DocBlock("t", 1, 0, DocKind.TABLE, "x", table=table)])
    assert [b.text for b in blocks] == ["Domestic Slab: 0-50 | Domestic Rate: 1.95"]


def _table_block(table: DocTable, text: str = "x") -> DocBlock:
    return DocBlock("t", 1, 0, DocKind.TABLE, text, table=table)


@pytest.mark.parametrize(
    ("table", "lines"),
    [
        (DocTable(rows=(("Slab", "Rate"),), header_rows=1), ["column_1: Slab | column_2: Rate"]),
        (
            DocTable(rows=(("Slab", "Rate"), ("0-50", "1.95")), header_rows=2),
            ["column_1: Slab | column_2: Rate", "column_1: 0-50 | column_2: 1.95"],
        ),
        (  # a header over blank rows: the header is all the text there is
            DocTable(rows=(("Slab", "Rate"), ("", ""), (" ", "")), header_rows=1),
            ["column_1: Slab | column_2: Rate"],
        ),
        (DocTable(rows=(("", "1.95"),), header_rows=0), ["column_2: 1.95"]),
    ],
)
def test_a_table_with_no_body_is_rendered_and_not_lost(table: DocTable, lines: list[str]) -> None:
    blocks, _ = blocks_from_docir([_table_block(table)])
    assert [(b.kind, b.text) for b in blocks] == [(BlockKind.TABLE, line) for line in lines]


def test_a_table_of_blank_cells_keeps_the_blocks_own_text() -> None:
    blank = DocTable(rows=(("", ""), ("", "")), header_rows=1)
    blocks, _ = blocks_from_docir([_table_block(blank, "Slab Rate 0-50 1.95")])
    assert [(b.kind, b.text) for b in blocks] == [(BlockKind.TABLE, "Slab Rate 0-50 1.95")]
    assert blocks_from_docir([_table_block(blank, "  ")]) == ((), 0)


def test_a_grid_that_repeats_one_long_cell_is_not_rendered_in_full() -> None:
    # 40,000 cells of one 2,000 character text: what a 12 KB reply with spans expands to.
    # Rendered in full it is 80 MB; measured against what it takes to write down, it is refused.
    note = "n" * 2000
    table = DocTable(rows=((note,) * 199 + ("Rate",), *(((note,) * 199 + ("1.95",),) * 200)))
    with pytest.raises(IngestionError) as caught:
        blocks_from_docir([_table_block(table)])
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "table_output_too_large"


def test_a_table_of_short_repeated_values_is_still_rendered() -> None:
    table = DocTable(
        rows=(("Area", "Applies", "Category"), *((f"Zone {i}", "Yes", "LT") for i in range(2000)))
    )
    blocks, _ = blocks_from_docir([_table_block(table)])
    assert len(blocks) == 2000
    assert blocks[-1].text == "Area: Zone 1999 | Applies: Yes | Category: LT"


def _narrow_table(header: int) -> DocTable:
    """One column: a header of `header` characters over 512 one-digit rows."""
    return DocTable(rows=(("H" * header,), *((("1",),) * 512)))


def _tables(count: int, header: int) -> list[DocBlock]:
    table = _narrow_table(header)
    return [DocBlock(f"t{i}", 1, i, DocKind.TABLE, "x", table=table) for i in range(count)]


def test_a_thousand_small_tables_are_refused_before_a_line_is_built() -> None:
    # What a 4 MB reply of 1,018 small tables expands to. Each renders a megabyte and is
    # inside what one table alone may; given one allowance each they render a gigabyte.
    assert sum(map(len, table_lines(_narrow_table(2040)))) > 1_000_000
    blocks = _tables(1018, 2040)
    with _traced_peak() as peak:
        with pytest.raises(IngestionError) as caught:
            blocks_from_docir(blocks, flat=True)
        assert peak() < 64 * 1024 * 1024
        assert peak() < 1024 * 1024  # the sizes are counted, the lines never made
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "table_output_too_large"


def test_the_tables_of_one_call_share_one_allowance() -> None:
    # One megabyte over sixteen times what the tables take to write down, for the call.
    assert len(blocks_from_docir(_tables(1, 2040))[0]) == 512
    with pytest.raises(IngestionError):
        blocks_from_docir(_tables(2, 2040))
    # Many honest tables are well inside it: 200 tables of 512 short rows.
    blocks, _ = blocks_from_docir(_tables(200, 4))
    assert len(blocks) == 200 * 512
    assert blocks[-1].text == "HHHH: 1"


def test_a_tables_size_is_counted_exactly_as_it_is_rendered() -> None:
    # `table_size` is the refusal; it must be the length of what `table_lines` builds.
    rng = random.Random(20261224)  # noqa: S311 - a seeded fuzz, nothing secret
    cells = ("", " ", "Slab", "Rate:", "1.95", " 40 ", "Slab", "x" * 70, "a\u00a0", "0-50 :-")
    for _ in range(2000):
        width = rng.randrange(5)
        rows = tuple(
            tuple(rng.choice(cells) for _ in range(width)) for _ in range(rng.randrange(9))
        )
        table = DocTable(rows, header_rows=rng.randrange(len(rows) + 1))
        assert table_size(table, 10**9) == sum(map(len, table_lines(table)))
    table = DocTable((("Slab", "Rate"), ("0-50", "1.95"), ("51-100", "3.10")))
    assert table_size(table, 10**9) == len("Slab: 0-50 | Rate: 1.95") + len(
        "Slab: 51-100 | Rate: 3.10"
    )
    assert table_size(table, 5) == len("Slab: 0-50 | Rate: 1.95")  # past the limit: no further


def test_header_rows_past_the_cap_are_rendered_as_body_rows() -> None:
    # Stacking compares every level of a column with the ones above it: a table from the
    # wire or built by hand may claim any number of header rows.
    table = DocTable(rows=(("h0",), ("h1",), ("h2",), ("h3",), ("h4",), ("1.95",)), header_rows=5)
    blocks, _ = blocks_from_docir([_table_block(table)])
    assert [b.text for b in blocks] == ["h0 h1 h2: h3", "h0 h1 h2: h4", "h0 h1 h2: 1.95"]
    tall = DocTable(
        rows=tuple(tuple(f"h{row}c{col}" for col in range(40)) for row in range(1500)),
        header_rows=1499,
    )
    lines = table_lines(tall)
    assert len(lines) == 1497
    assert lines[-1].startswith("h0c0 h1c0 h2c0: h1499c0 | h0c1 h1c1 h2c1: h1499c1")


def test_flat_output_has_no_headings_and_no_paths() -> None:
    blocks, _ = blocks_from_docir(_document().blocks, flat=True)
    assert all(b.kind is not BlockKind.HEADING and b.path == () for b in blocks)
    assert blocks[0].text == "3. Security deposit"  # kept as a line for the structure stage


def test_reading_order_comes_from_order_not_position() -> None:
    late = DocBlock("x", 1, 5, DocKind.PARAGRAPH, "second")
    early = DocBlock("y", 1, 2, DocKind.PARAGRAPH, "first")
    blocks, _ = blocks_from_docir([late, early])
    assert [b.text for b in blocks] == ["first", "second"]


def test_a_heading_without_a_path_is_a_paragraph() -> None:
    blocks, _ = blocks_from_docir([DocBlock("h", 1, 0, DocKind.TITLE, "Tariff Order")])
    assert blocks[0].kind is BlockKind.PARAGRAPH


def test_blank_blocks_are_skipped() -> None:
    blocks, dropped = blocks_from_docir([DocBlock("e", 1, 0, DocKind.PARAGRAPH, "   ")])
    assert blocks == ()
    assert dropped == 0


def test_a_parsed_document_becomes_docir() -> None:
    parsed = ParsedDocument(
        meta=DocumentMeta("", "application/pdf", page_count=2),
        blocks=(
            Block(BlockKind.HEADING, "3. Deposit", 1, ("3",)),
            Block(
                BlockKind.PARAGRAPH,
                "Refundable.",
                1,
                ("3",),
                (Box(1, 0.1, 0.2, 0.5, 0.25), Box(1, 0.1, 0.25, 0.8, 0.3)),
            ),
            Block(BlockKind.PARAGRAPH, "Read by OCR.", 2),
        ),
        pages=(PageFacts(1, 20, 0.0), PageFacts(2, 12, 1.0, route=PageRoute.OCR_VLM)),
    )
    document = docir_from_parsed(
        parsed, doc_id="d", sha256=SHA, extractor="pdfium", scores={2: 0.9}
    )
    assert [b.order for b in document.blocks] == [0, 1, 2]
    assert document.blocks[1].bbox == (0.1, 0.2, 0.8, 0.3)  # the bounds of its lines
    assert document.blocks[1].path == ("3",)
    assert [b.source_extractor for b in document.blocks] == ["pdfium", "pdfium", "ocr_vlm"]
    assert document.pages[1].route is PageRoute.OCR_VLM
    assert document.pages[1].quality_score == 0.9
    assert [(r.extractor, r.pages) for r in document.extractor_runs] == [
        ("pdfium", ()),
        ("ocr_vlm", (2,)),
    ]
    assert docir_from_wire(json.loads(json.dumps(docir_to_wire(document)))) == document


@pytest.mark.parametrize(
    "build",
    [
        lambda: DocTable(rows=(("a", "b"), ("c",))),
        lambda: DocTable(rows=(("a",),), header_rows=2),
        lambda: DocBlock("b", 0, 0, DocKind.PARAGRAPH, "x"),
        lambda: DocBlock("b", 1, -1, DocKind.PARAGRAPH, "x"),
        lambda: DocBlock("b", 1, 0, DocKind.PARAGRAPH, "x", confidence=2.0),
        lambda: DocBlock("b", 1, 0, DocKind.PARAGRAPH, "x", table=DocTable(rows=(("a",),))),
        lambda: DocPage(0),
        lambda: DocPage(1, quality_score=1.5),
        lambda: ExtractorRun("bad name"),
        lambda: ExtractorRun("ok", pages=(2, 2)),
        lambda: DocIR("d", "short", "application/pdf"),
        lambda: DocIR("d", SHA, "application/pdf", language_hints=("hi", "hi")),
    ],
)
def test_invalid_values_cannot_be_built(build: Any) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - each message differs; the type is the contract
        build()
