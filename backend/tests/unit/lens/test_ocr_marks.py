"""Signatures, stamps and logos: what a vision model "reads" in them is not text of the page.
The strings are what PaddleOCR-VL returned for real scribbles, logos and handwritten notes."""

from __future__ import annotations

from typing import Any

import pytest

from utinix.lens.api import PageRoute
from utinix.lens.internal.ocr import docir_blocks, parse_paddleocr_vl
from utinix.lens.internal.ocr_quality import judge_page

PRINT = "The approver must be at least one level above the requester."


def _read(*regions: tuple[str, str]) -> list[str]:
    result: dict[str, Any] = {
        "width": 1000,
        "height": 1000,
        "parsing_res_list": [
            {"block_label": label, "block_content": text, "block_bbox": [10, 10, 900, 90]}
            for label, text in regions
        ],
    }
    page = parse_paddleocr_vl(result, page=1)
    return [block.text for block in docir_blocks(page, PageRoute.OCR_VLM)]


@pytest.mark.parametrize(
    "scribble",
    [
        "MMMM",
        "WMM",
        "O",
        "3月26日",
        r"$ \frac{m\sin\alpha}{} $",
        "ཡིན་པ་ཡོད།",
        "॥॥॥॥॥",
    ],
)
@pytest.mark.parametrize("label", ["image", "seal"])
def test_a_scribble_in_a_picture_is_not_text(label: str, scribble: str) -> None:
    assert _read(("text", PRINT), (label, scribble)) == [PRINT]


@pytest.mark.parametrize(
    "note",
    ["उद्दीप्ता", "इति", "अंशु\nटिक्कर्त\nमहसूस", "24262", "100", "2017", "Meter replaced 3/3/26"],
)
def test_a_handwritten_note_labelled_a_picture_is_kept(note: str) -> None:
    assert _read(("text", PRINT), ("image", note)) == [PRINT, note]


@pytest.mark.parametrize("answer", ["OK", "No", "ना", "हा", "Off", "All"])
@pytest.mark.parametrize("label", ["image", "seal"])
def test_a_short_answer_in_a_picture_is_kept(label: str, answer: str) -> None:
    assert _read(("text", PRINT), (label, answer)) == [PRINT, answer]


@pytest.mark.parametrize(
    "answer",
    ["ok", "OK.", "O.K.", "N/A", "On", "না", "ના", "ਨਾ", "ନା", "نہ", "जी", "दो", "ना ।"],
)
def test_a_short_answer_is_kept_in_any_case_and_script_served(answer: str) -> None:
    assert _read(("text", PRINT), ("image", answer)) == [PRINT, answer]


@pytest.mark.parametrize(
    "scribble",
    [
        "DO",  # what the reader gave for a photo of chairs: Latin letters prove nothing
        "MM",
        "WM",
        "OO",
        "N",
        "5",
        "12",
        "MMM",
        "Offoffoff",
        "OK OK OK",
        "न",
        "मम",
        "ाी",
        "Oक",
        "ཀཁ",
        "॥",
    ],
)
def test_short_text_that_is_no_answer_is_still_dropped_from_a_picture(scribble: str) -> None:
    assert _read(("text", PRINT), ("image", scribble)) == [PRINT]


@pytest.mark.parametrize(
    "note",
    [
        "Insulation resistance of feeder 7 measured 500 M\u03a9, transformer 100 kVA",
        "Insulation resistance 500 M\u2126",
        "Load factor cos \u03c6 0.92 at feeder 12",
        r"Seal intact $ \checkmark $ meter number 24262",
        r"Meter 24262 replaced, load is 5 $ \mathrm{kW} $, sealed on 3/3/26",
        r"उपभोक्ता ने कहा 5 $ \times $ 10 मीटर",
        "O\u1e0diś\u0101 Vidyut Niyam 2004",
        "₹50",
    ],
)
def test_one_symbol_does_not_cost_a_note_its_words(note: str) -> None:
    assert _read(("text", PRINT), ("image", note)) == [PRINT, note]


@pytest.mark.parametrize("symbol", ["\u03a9", "\u0394", "\ufe91\ufea0\ufee0\ufef0"])
def test_a_unit_or_urdu_in_presentation_forms_is_kept_as_text(symbol: str) -> None:
    assert _read(("text", PRINT), ("text", symbol)) == [PRINT, symbol]


def test_a_page_with_only_a_little_foreign_text_is_not_made_blank() -> None:
    assert _read(("text", "本公司規定所有員工必須遵守"), ("image", "MMMM")) == [
        "本公司規定所有員工必須遵守"
    ]


@pytest.mark.parametrize("scribble", ["ཀ་ཀ་ཀ་ཀ་", "॥॥॥॥॥", "3月26日"])
def test_a_signature_taken_for_a_line_of_text_is_dropped(scribble: str) -> None:
    assert _read(("text", PRINT), ("text", scribble)) == [PRINT]


def test_short_text_is_kept_as_the_reader_labelled_it() -> None:
    assert _read(("text", "O"), ("text", "MMMM"), ("number", "3")) == ["O", "MMMM", "3"]


def test_a_page_in_a_foreign_script_is_left_for_the_gate() -> None:
    lines = [("text", "本公司規定所有員工必須遵守")] * 5
    assert len(_read(*lines)) == 5


def _verdict(text: str) -> str:
    page = parse_paddleocr_vl(
        {
            "width": 1000,
            "height": 1000,
            "parsing_res_list": [
                {"block_label": "text", "block_content": text, "block_bbox": [10, 10, 900, 90]}
            ],
        },
        page=1,
    )
    return judge_page(docir_blocks(page, PageRoute.OCR_VLM)).reason


@pytest.mark.parametrize(
    "run", ["2.2 Billed units: " + "2." * 2000, " ".join(map(str, range(1, 1040)))]
)
def test_a_reader_that_ran_on_in_digits_is_refused(run: str) -> None:
    assert _verdict(PRINT + "\n" + run) == "repetition"


@pytest.mark.parametrize(
    "text",
    [
        "1. Scope " + ". " * 300 + "4",
        "\n".join(["0"] * 400),
        PRINT + "\n" + " ".join(map(str, range(1, 32))),
    ],
)
def test_leaders_zero_columns_and_a_calendar_have_not_run_on(text: str) -> None:
    assert _verdict(text) == ""


def test_a_number_too_long_to_count_is_judged_and_not_an_error() -> None:
    assert _verdict(PRINT + "\n" + "7" * 5000 + " " + " ".join(["0"] * 60)) == ""
