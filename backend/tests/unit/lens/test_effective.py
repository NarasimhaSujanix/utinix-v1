"""Effective dates from document text, and the request-wins resolution."""

from __future__ import annotations

from datetime import date

import pytest

from utinix.lens.internal.effective import effective_dates, resolve_window
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument


def _doc(*texts: str) -> ParsedDocument:
    return ParsedDocument(
        meta=DocumentMeta(title="", media_type="text/plain"),
        blocks=tuple(Block(kind=BlockKind.PARAGRAPH, text=text) for text in texts),
    )


def _meta(start: date | None = None, end: date | None = None) -> DocumentMeta:
    return DocumentMeta(title="", media_type="text/plain", effective_from=start, effective_to=end)


def test_wef_long_form() -> None:
    assert effective_dates(_doc("Tariff w.e.f. 1st April, 2026.")) == (date(2026, 4, 1), None)


def test_month_first_and_short_month_forms() -> None:
    assert effective_dates(_doc("effective from April 1, 2026"))[0] == date(2026, 4, 1)
    assert effective_dates(_doc("effective from 1 Apr 2026"))[0] == date(2026, 4, 1)


def test_numeric_dates_are_day_first() -> None:
    for text in ("with effect from 01.04.2026", "wef 01/04/2026", "w.e.f. 01-04-2026"):
        assert effective_dates(_doc(text)) == (date(2026, 4, 1), None)


def test_iso_date() -> None:
    assert effective_dates(_doc("effective date: 2026-04-01"))[0] == date(2026, 4, 1)


def test_valid_till_sets_to() -> None:
    assert effective_dates(_doc("valid till 31 March 2027")) == (None, date(2027, 3, 31))


def test_from_and_to_together() -> None:
    text = "Comes into force on 1 April 2026 and shall remain in force until 31 March 2027."
    assert effective_dates(_doc(text)) == (date(2026, 4, 1), date(2027, 3, 31))


def test_immediate_effect_gives_none() -> None:
    assert effective_dates(_doc("with immediate effect, until further orders")) == (None, None)


def test_untriggered_dates_are_ignored() -> None:
    assert effective_dates(_doc("Order dated 15 April 2025 issued.")) == (None, None)


def test_date_beyond_the_window_is_ignored() -> None:
    assert effective_dates(_doc("with effect from " + "x" * 60 + " 1 April 2026")) == (None, None)


def test_two_different_from_dates_is_ambiguous() -> None:
    text = "w.e.f. 1 April 2026 for A and w.e.f. 1 July 2026 for B"
    assert effective_dates(_doc(text)) == (None, None)


def test_the_same_from_date_twice_is_not_ambiguous() -> None:
    text = "w.e.f. 1 April 2026 ... effective from 01.04.2026"
    assert effective_dates(_doc(text))[0] == date(2026, 4, 1)


def test_to_not_after_from_is_dropped() -> None:
    text = "w.e.f. 1 April 2026, valid till 1 April 2026"
    assert effective_dates(_doc(text)) == (date(2026, 4, 1), None)


def test_invalid_date_is_ignored() -> None:
    assert effective_dates(_doc("w.e.f. 31.02.2026")) == (None, None)


def test_two_digit_year_is_ignored() -> None:
    assert effective_dates(_doc("w.e.f. 01.04.26")) == (None, None)


def test_request_dates_win() -> None:
    meta = _meta(date(2026, 4, 1), date(2027, 3, 31))
    assert resolve_window(date(2026, 6, 1), date(2028, 1, 1), meta) == (
        date(2026, 6, 1),
        date(2028, 1, 1),
    )


def test_text_dates_fill_gaps() -> None:
    meta = _meta(date(2026, 4, 1), date(2027, 3, 31))
    assert resolve_window(None, None, meta) == (date(2026, 4, 1), date(2027, 3, 31))


def test_text_to_before_request_from_is_dropped() -> None:
    assert resolve_window(date(2027, 6, 1), None, _meta(None, date(2027, 3, 31))) == (
        date(2027, 6, 1),
        None,
    )


def test_text_from_on_or_after_request_to_is_dropped() -> None:
    meta = _meta(date(2026, 4, 1), None)
    assert resolve_window(None, date(2026, 3, 31), meta) == (None, date(2026, 3, 31))
    assert resolve_window(None, date(2026, 4, 1), meta) == (None, date(2026, 4, 1))


def test_request_from_is_never_dropped() -> None:
    meta = _meta(None, None)
    assert resolve_window(date(2026, 4, 1), date(2026, 3, 31), meta) == (
        date(2026, 4, 1),
        date(2026, 3, 31),
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "with effect from",
        "w.e.f.",
        "wef",
        "effective from",
        "effective date:",
        "comes into force on",
        "come into force from",
        "comes into force with effect from",
        "in force from",
        "takes effect on",
        "takes effect from",
    ],
)
def test_every_from_trigger(phrase: str) -> None:
    assert effective_dates(_doc(f"{phrase} 1 April 2026"))[0] == date(2026, 4, 1)


@pytest.mark.parametrize(
    "phrase",
    [
        "valid till",
        "valid until",
        "valid up to",
        "valid upto",
        "in force till",
        "shall remain in force until",
        "in force up to",
        "effective till",
        "effective until",
        "effective up to",
        "expires on",
    ],
)
def test_every_to_trigger(phrase: str) -> None:
    assert effective_dates(_doc(f"{phrase} 31 March 2027")) == (None, date(2027, 3, 31))


def _table_doc(*rows: str) -> ParsedDocument:
    return ParsedDocument(
        meta=DocumentMeta(title="", media_type="text/plain"),
        blocks=tuple(Block(kind=BlockKind.TABLE, text=row) for row in rows),
    )


def test_an_end_date_in_a_table_row_is_ignored() -> None:
    assert effective_dates(_table_doc("Licensee: ABC Contractors | Valid upto: 31.03.2025")) == (
        None,
        None,
    )


@pytest.mark.parametrize(
    "text",
    [
        "The earlier order shall remain in force till 30.06.2025.",
        "Order No. ERC/12 dated 01.01.2024 shall remain in force till 31.03.2025.",
        "The earlier order, as amended by this notification, shall remain in force till "
        "30.06.2025.",
        "The previous Regulations shall be valid up to 31.03.2025.",
    ],
)
def test_an_end_date_about_another_instrument_is_ignored(text: str) -> None:
    assert effective_dates(_doc(text)) == (None, None)


@pytest.mark.parametrize(
    "text",
    [
        "This order shall remain in force till 31.03.2027.",
        "These Regulations shall remain in force up to 31.03.2027.",
        "The tariff determined in this Tariff Order shall remain in force till 31.03.2027.",
        "Validity: Valid upto 31.03.2027",
        "In order to avoid hardship, the rates shall be valid till 31.03.2027.",
    ],
)
def test_an_end_date_about_this_document_is_read(text: str) -> None:
    assert effective_dates(_doc(text)) == (None, date(2027, 3, 31))


def test_an_end_date_after_another_instruments_sentence_is_still_read() -> None:
    text = "The earlier order stands withdrawn. This order is valid till 31.03.2027."
    assert effective_dates(_doc(text)) == (None, date(2027, 3, 31))


def test_an_end_trigger_and_date_in_different_blocks_set_nothing() -> None:
    assert effective_dates(_doc("This order is valid till", "31.03.2027")) == (None, None)
