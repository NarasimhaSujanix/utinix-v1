"""Row rendering shared by the tabular readers: header stacking, key-value sheets, output caps."""

from __future__ import annotations

import itertools
import re

import pytest

from utinix.lens.internal.extractors.rows import (
    clean_headers,
    clean_key,
    key_tail,
    key_value_rows,
    output_limit,
    render_row,
    render_rows,
    stack_headers,
    subheader_rows,
)
from utinix.lens.internal.failures import FailureReason, IngestionError


@pytest.mark.parametrize(
    ("header_rows", "keys"),
    [
        ([["Consumer", "Consumer"], ["No", "Name"]], ["Consumer No", "Consumer Name"]),
        ([["Consumer"], ["No"]], ["Consumer No"]),
        (
            [["Energy charge", "Energy charge"], ["0-50", "51-100"]],
            ["Energy charge 0-50", "Energy charge 51-100"],
        ),
        (
            [["Charges", "Charges"], ["Energy", "Energy"], ["0-50", "51-100"]],
            ["Charges Energy 0-50", "Charges Energy 51-100"],
        ),
        ([["Rate", "Slab"], ["Rate", "Band"], ["Fixed", "Band"]], ["Rate Fixed", "Slab Band"]),
    ],
)
def test_grouped_headers_join_with_a_space_so_shield_reads_the_label(
    header_rows: list[list[str]], keys: list[str]
) -> None:
    assert stack_headers(header_rows) == keys
    assert "\u203a" not in "".join(keys)


def test_the_row_key_is_consumer_no() -> None:
    headers = stack_headers([["Consumer", "Units"], ["No", ""]])
    assert render_row(headers, ["12345678", "120"]) == "Consumer No: 12345678 | Units: 120"


def test_a_repeated_header_value_is_kept_once_and_short_rows_pad() -> None:
    assert stack_headers([["Rate", "Slab"], ["Rate"]]) == ["Rate", "Slab"]
    assert stack_headers([]) == []


def test_clean_key_drops_trailing_colons_and_collapses_whitespace() -> None:
    assert clean_key("Consumer  No :") == "Consumer No"
    assert clean_key("Service No.:-") == "Service No."
    assert clean_key("Name") == "Name"


def test_the_key_tail_scan_agrees_with_the_pattern_it_replaced() -> None:
    """Every string of up to 7 characters over the characters that matter: same tail, same cut."""
    pattern = re.compile(r"(?:\s*[:\uff1a]+\s*-?)+\s*$")  # the old rule; exponential on long input
    for length in range(8):
        for letters in itertools.product("a :\uff1a-\n", repeat=length):
            text = "".join(letters)
            found = pattern.search(text)
            assert key_tail(text) == (found.start() if found else None), repr(text)


def test_a_long_run_of_colons_is_scanned_once() -> None:
    """A cell like this took the old pattern hours (it doubled with every two colons)."""
    cell = "k" + ":" * 200_000 + "x"
    assert key_tail(cell) is None
    assert clean_key(cell) == cell
    assert clean_key("k" + " :-" * 100_000) == "k"


def test_duplicate_headers_get_a_suffix_so_pairs_stay_unambiguous() -> None:
    assert clean_headers(["Rate", "Rate", "", ""]) == ["Rate", "Rate (2)", "", ""]


def test_subheader_rows_count_text_rows_only_when_cells_were_merged() -> None:
    rows = [["Energy charge", ""], ["0-50", "51-100"], ["1.95", "2.50"]]
    assert subheader_rows(rows, merged_across=True) == 2
    assert subheader_rows(rows, merged_across=False) == 1


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        (
            [["Consumer No:", "12345678"], ["Name", "Ramesh"], ["Bill Date", "01-04-2024"]],
            ["Consumer No: 12345678", "Name: Ramesh", "Bill Date: 01-04-2024"],
        ),
        ([["Name:", "Ramesh"], ["Units", "120"]], ["Name: Ramesh", "Units: 120"]),
    ],
)
def test_structured_shapes_render_as_label_value(
    rows: list[list[str]], expected: list[str]
) -> None:
    assert key_value_rows(rows, header_possible=True) == expected


@pytest.mark.parametrize(
    "rows",
    [
        [["Category", "Rate"], ["LT-1", "4.50"], ["LT-2", "6.00"]],
        [["Name", "Units"]],  # a header row, not a label and a value
        [["Zone", "Load"], ["Zone", "42"]],  # labels must be distinct
        [["a", "b", "c"], ["d", "e", "f"]],  # three columns is a table
        [["Only"], ["One"]],  # no value anywhere
    ],
)
def test_other_shapes_are_not_key_value(rows: list[list[str]]) -> None:
    assert key_value_rows(rows, header_possible=True) is None


def test_a_label_table_without_a_header_row_is_key_value_when_headers_are_not_expected() -> None:
    assert key_value_rows([["Name", "Units"]], header_possible=False) == ["Name: Units"]


def test_rendered_rows_stop_at_the_output_limit() -> None:
    with pytest.raises(IngestionError) as caught:
        render_rows(["a"], [["x" * 10]] * 5, limit=30)
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "table_output_too_large"


def test_a_header_only_table_renders_nothing() -> None:
    assert render_rows(["a", "b"], [], limit=None) == []


def test_the_output_limit_scales_with_the_input_and_is_bounded() -> None:
    assert output_limit(10) == 16 * 10 + 1024 * 1024
    assert output_limit(10**9) == 256 * 1024 * 1024
