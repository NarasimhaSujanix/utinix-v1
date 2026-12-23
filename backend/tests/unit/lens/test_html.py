"""HTML tables: spans, stacked headers, captions, and the caps that bound a crafted page."""

from __future__ import annotations

import time
import tracemalloc

import pytest

from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta

_MIB = 1024 * 1024


def _parse(markup: str) -> list[tuple[BlockKind, str]]:
    meta = DocumentMeta(title="t", media_type="text/html")
    doc = TextExtractor().parse(markup.encode(), meta)
    return [(block.kind, block.text) for block in doc.blocks]


def _rows(markup: str) -> list[str]:
    return [text for _, text in _parse(markup)]


def test_html_rowspan_and_colspan_keep_values_under_their_headers() -> None:
    assert _rows("""<table><tr><th>Category</th><th>Slab</th><th>Rate</th></tr>
        <tr><td rowspan="2">LT-I Domestic</td><td>0-50</td><td>1.95</td></tr>
        <tr><td>51-100</td><td>3.10</td></tr>
        <tr><td rowspan="2" colspan="2">LT-II Non-domestic</td><td>5.00</td></tr>
        <tr><td>6.00</td></tr></table>""") == [
        "Category: LT-I Domestic | Slab: 0-50 | Rate: 1.95",
        "Category: LT-I Domestic | Slab: 51-100 | Rate: 3.10",
        "Category: LT-II Non-domestic | Slab: LT-II Non-domestic | Rate: 5.00",
        "Category: LT-II Non-domestic | Slab: LT-II Non-domestic | Rate: 6.00",
    ]


def test_html_rowspan_zero_spans_to_the_end_and_spans_never_go_stale() -> None:
    assert _rows("""<table><tr><th>Cat</th><th>Slab</th><th>Rate</th></tr>
        <tr><td rowspan="0">LT-III</td><td>0-50</td><td>5.00</td></tr>
        <tr><td>51-100</td><td>6.00</td></tr></table>""") == [
        "Cat: LT-III | Slab: 0-50 | Rate: 5.00",
        "Cat: LT-III | Slab: 51-100 | Rate: 6.00",
    ]
    rows = _rows("""<table><tr><th>A</th><th>B</th><th>C</th></tr>
        <tr><td colspan="3">merged</td></tr>
        <tr><table><tr><th>k</th></tr><tr><td>v</td></tr></table></tr></table>""")
    assert rows[0] == "A: merged | B: merged | C: merged"
    assert rows[-1] == "A: k: v"


def test_html_two_row_header_keeps_slab_bands_with_their_rates() -> None:
    assert _rows("""<table>
        <tr><th rowspan="2">Category</th><th colspan="3">Energy charge (Rs/kWh)</th></tr>
        <tr><th>0-50</th><th>51-100</th><th>101-200</th></tr>
        <tr><td>LT-I Domestic</td><td>1.95</td><td>3.10</td><td>4.80</td></tr></table>""") == [
        "Category: LT-I Domestic | Energy charge (Rs/kWh) \u203a 0-50: 1.95 | "
        "Energy charge (Rs/kWh) \u203a 51-100: 3.10 | "
        "Energy charge (Rs/kWh) \u203a 101-200: 4.80"
    ]
    assert _rows("""<table><thead><tr><td>Slab</td><td colspan="2">Rate</td></tr>
        <tr><td></td><td>Fixed</td><td>Energy</td></tr></thead>
        <tbody><tr><td>0-50</td><td>10</td><td>1.95</td></tr></tbody></table>""") == [
        "Slab: 0-50 | Rate \u203a Fixed: 10 | Rate \u203a Energy: 1.95"
    ]


def test_html_caption_stray_text_and_block_tags_in_cells_are_kept() -> None:
    blocks = _parse("""<table><caption>Table 4: Retail tariff FY 2024-25</caption>
        Schedule A<tr>stray<th><p>Rate</p><p>Rs 5</p></th><th>y</th></tr>
        <tr><td>1</td><td>2</td></tr></table>""")
    assert blocks[0] == (BlockKind.CAPTION, "Table 4: Retail tariff FY 2024-25")
    assert blocks[1] == (BlockKind.PARAGRAPH, "Schedule A stray")
    assert blocks[-1] == (BlockKind.TABLE, "Rate Rs 5: 1 | y: 2")


@pytest.mark.parametrize("cells", [20, 80])
def test_html_span_amplification_is_a_typed_too_large(cells: int) -> None:
    cell = '<td colspan="50" rowspan="1000">' + "x" * 200 + "</td>"
    markup = "<table><tr>" + "<th>h</th>" * 3 + "</tr><tr>" + cell * cells + "</tr>"
    markup += "<tr></tr>" * 1000 + "</table>"
    tracemalloc.start()
    started = time.monotonic()
    try:
        with pytest.raises(IngestionError) as caught:
            _parse(markup)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code.startswith("html_")
    assert time.monotonic() - started < 5
    assert peak < 100 * _MIB


def test_html_rendered_output_is_capped_relative_to_the_input() -> None:
    header = "<tr>" + "".join(f"<th>{'H' * 300}{i}</th>" for i in range(60)) + "</tr>"
    body = ("<tr>" + "<td>1</td>" * 60 + "</tr>") * 800
    with pytest.raises(IngestionError) as caught:
        _parse(f"<table>{header}{body}</table>")
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "html_output_too_large"


def test_html_script_style_nested_tables_entities() -> None:
    page = """<!DOCTYPE html><html><head><title>TITLEMARK</title>
    <style>.x{color:red} STYLEMARK</style><script>var s = "SCRIPTMARK";</script></head>
    <body><h1>Supply Code</h1><p>Fees &amp; charges &lt;apply&gt; &nbsp;here.</p>
    <h2>Schedule</h2>
    <table><tr><th>Item</th><th>Detail</th></tr>
      <tr><td>Meter</td><td><table><tr><th>Type</th><th>Fee</th></tr>
        <tr><td>Single phase</td><td>500</td></tr></table></td></tr>
      <tr><td colspan="2">Spans both</td></tr></table>
    <p>After the table.</p></body></html>"""
    meta = DocumentMeta(title="t", media_type="text/html")
    doc = TextExtractor().parse(page.encode(), meta)
    text = doc.text()
    for mark in ("STYLEMARK", "SCRIPTMARK"):
        assert mark not in text
    assert "Fees & charges <apply> here." in text
    assert "Item: Meter | Detail: Type: Single phase | Fee: 500" in text
    assert "Item: Spans both | Detail: Spans both" in text
    assert text.endswith("After the table.")
    assert any(block.path == ("Supply Code", "Schedule") for block in doc.blocks)


@pytest.mark.parametrize(
    "markup",
    ["<table>" * 20_000, "<table><tr><td>" * 5_000],
    ids=["unclosed_tables", "nested_cells"],
)
def test_html_deeply_nested_tables_are_a_typed_too_large_and_fast(markup: str) -> None:
    started = time.monotonic()
    with pytest.raises(IngestionError) as caught:
        _parse(markup)
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "html_tables_too_deep"
    assert time.monotonic() - started < 2


def test_html_rowspan_zero_stops_at_the_end_of_its_section() -> None:
    assert _rows("""<table><thead><tr><th>A</th><th>B</th></tr></thead>
        <tbody><tr><td rowspan="0">x</td><td>1</td></tr><tr><td>2</td></tr></tbody>
        <tbody><tr><td>y</td><td>3</td></tr></tbody></table>""") == [
        "A: x | B: 1",
        "A: x | B: 2",
        "A: y | B: 3",
    ]
