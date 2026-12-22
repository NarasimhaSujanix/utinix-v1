"""Word's automatic numbering from numbering.xml (KN-06)."""

from __future__ import annotations

from xml.etree import ElementTree as ET  # parses trusted literals only

import pytest

from utinix.lens.internal.extractors.docx_numbering import (
    DocxNumbering,
    W,
    format_number,
    num_pr,
    resolve,
)

_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _lvl(ilvl: int, fmt: str, text: str, *, start: int = 1, extra: str = "") -> str:
    return (
        f'<w:lvl w:ilvl="{ilvl}"><w:start w:val="{start}"/><w:numFmt w:val="{fmt}"/>'
        f'{extra}<w:lvlText w:val="{text}"/></w:lvl>'
    )


def _numbering(*parts: str) -> DocxNumbering:
    return DocxNumbering.from_element(
        ET.fromstring(f"<w:numbering {_NS}>{''.join(parts)}</w:numbering>")  # noqa: S314
    )


_CLAUSES = (
    '<w:abstractNum w:abstractNumId="90">'
    + _lvl(0, "decimal", "%1.")
    + _lvl(1, "decimal", "%1.%2")
    + _lvl(2, "lowerLetter", "(%3)")
    + "</w:abstractNum>"
)
_CHAPTERS = (
    '<w:abstractNum w:abstractNumId="91">'
    + _lvl(0, "upperRoman", "Chapter %1")
    + _lvl(1, "decimal", "%1.%2", extra="<w:isLgl/>")
    + "</w:abstractNum>"
)


def _num(num_id: int, abstract: int, restart: int | None = None) -> str:
    override = (
        f'<w:lvlOverride w:ilvl="0"><w:startOverride w:val="{restart}"/></w:lvlOverride>'
        if restart is not None
        else ""
    )
    return f'<w:num w:numId="{num_id}"><w:abstractNumId w:val="{abstract}"/>{override}</w:num>'


def _word_document() -> DocxNumbering:
    return _numbering(
        _CLAUSES, _CHAPTERS, _num(900, 90), _num(901, 90), _num(902, 90, 1), _num(910, 91)
    )


def test_numbering_matches_word() -> None:
    numbering = _word_document()
    # Tariffs, Domestic, (a), an empty numbered paragraph, Commercial, Billing, Metering.
    labels = [
        numbering.label(num, ilvl)
        for num, ilvl in (
            ("900", 0), ("900", 1), ("900", 2), ("900", 1), ("900", 1),
            ("901", 0), ("902", 0), ("910", 0), ("910", 1),
            ("900", 0), ("900", 0), ("900", 0),
        )
    ]  # fmt: skip
    assert labels == [
        "1.", "1.1", "(a)", "1.2", "1.3",  # the empty paragraph took 1.2
        "2.",  # a second numId on the same abstractNum continues the first list
        "1.",  # startOverride restarts the list
        "Chapter I", "1.1",  # isLgl: decimal throughout, never "I.1"
        "2.", "3.", "4.",  # table cells and the next clause go on from the restart
    ]  # fmt: skip


def test_a_level_resets_the_levels_below_it() -> None:
    numbering = _word_document()
    assert [numbering.label("900", lvl) for lvl in (0, 1, 1, 0, 1, 2)] == [
        "1.", "1.1", "1.2", "2.", "2.1", "(a)",
    ]  # fmt: skip


def test_a_start_value_is_honoured_and_a_restart_applies_once() -> None:
    numbering = _numbering(
        '<w:abstractNum w:abstractNumId="1">'
        + _lvl(0, "decimal", "%1)", start=5)
        + "</w:abstractNum>",
        _num(1, 1, restart=3),
    )
    assert [numbering.label("1", 0) for _ in range(3)] == ["3)", "4)", "5)"]


def test_a_whole_lvl_override_replaces_the_level() -> None:
    override = (
        '<w:num w:numId="2"><w:abstractNumId w:val="90"/><w:lvlOverride w:ilvl="0">'
        + _lvl(0, "lowerRoman", "(%1)")
        + "</w:lvlOverride></w:num>"
    )
    numbering = _numbering(_CLAUSES, override)
    assert [numbering.label("2", 0) for _ in range(3)] == ["(i)", "(ii)", "(iii)"]


def test_bullets_none_and_unknown_lists_add_no_label() -> None:
    numbering = _numbering(
        '<w:abstractNum w:abstractNumId="3">'
        + _lvl(0, "bullet", "\u2022")
        + _lvl(1, "none", "%2")
        + "</w:abstractNum>",
        _num(3, 3),
    )
    assert numbering.label("3", 0) == ""
    assert numbering.label("3", 1) == ""
    assert numbering.label("3", 7) == ""
    assert numbering.label("404", 0) == ""


def test_a_document_without_numbering_labels_nothing() -> None:
    assert DocxNumbering.from_element(None).label("1", 0) == ""


@pytest.mark.parametrize(
    ("fmt", "n", "expected"),
    [
        ("decimal", 12, "12"),
        ("decimalZero", 3, "03"),
        ("lowerLetter", 1, "a"),
        ("lowerLetter", 26, "z"),
        ("lowerLetter", 27, "aa"),
        ("upperLetter", 2, "B"),
        ("lowerRoman", 4, "iv"),
        ("lowerRoman", 1994, "mcmxciv"),
        ("upperRoman", 9, "IX"),
        ("somethingNew", 7, "7"),
    ],
)
def test_number_formats(fmt: str, n: int, expected: str) -> None:
    assert format_number(fmt, n) == expected


def _ppr(num_id: str | None = None, ilvl: int | None = None) -> ET.Element:
    ppr = ET.fromstring(f"<w:pPr {_NS}/>")  # noqa: S314
    numpr = ET.SubElement(ppr, f"{W}numPr")
    if ilvl is not None:
        ET.SubElement(numpr, f"{W}ilvl").set(f"{W}val", str(ilvl))
    if num_id is not None:
        ET.SubElement(numpr, f"{W}numId").set(f"{W}val", num_id)
    return ppr


def test_a_paragraph_takes_its_numbering_from_its_own_ppr_then_its_styles() -> None:
    assert num_pr(_ppr("5", 2)) == ("5", 2)
    assert num_pr(None) == (None, None)
    own_level_only = _ppr(ilvl=1)
    style_list = _ppr("8", 0)
    assert resolve([own_level_only, style_list]) == ("8", 1)
    assert resolve([None, None]) is None


def test_numid_zero_switches_numbering_off() -> None:
    assert resolve([_ppr("0", 0), _ppr("8", 0)]) is None


def test_lvl_restart_zero_never_restarts_a_level() -> None:
    numbering = _numbering(
        '<w:abstractNum w:abstractNumId="7">'
        + _lvl(0, "decimal", "%1.")
        + _lvl(1, "decimal", "%2)", extra='<w:lvlRestart w:val="0"/>')
        + "</w:abstractNum>",
        _num(7, 7),
    )
    assert [numbering.label("7", lvl) for lvl in (0, 1, 1, 0, 1)] == ["1.", "1)", "2)", "2.", "3)"]


def test_lvl_restart_names_the_last_level_that_restarts() -> None:
    numbering = _numbering(
        '<w:abstractNum w:abstractNumId="8">'
        + _lvl(0, "decimal", "%1.")
        + _lvl(1, "decimal", "%1.%2")
        + _lvl(2, "decimal", "%3)", extra='<w:lvlRestart w:val="1"/>')
        + "</w:abstractNum>",
        _num(8, 8),
    )
    labels = [numbering.label("8", lvl) for lvl in (0, 1, 2, 1, 2, 0, 1, 2)]
    # level 3 restarts after level 1 only, not after level 2
    assert labels == ["1.", "1.1", "1)", "1.2", "2)", "2.", "2.1", "1)"]


def test_a_style_that_sets_only_numid_takes_its_level_from_the_list() -> None:
    numbering = _numbering(
        '<w:abstractNum w:abstractNumId="9">'
        + _lvl(0, "decimal", "%1.")
        + _lvl(1, "decimal", "%1.%2", extra='<w:pStyle w:val="Clause2"/>')
        + "</w:abstractNum>",
        _num(9, 9),
    )
    assert numbering.ilvl_for_style("9", "Clause2") == 1
    assert numbering.ilvl_for_style("9", "Other") is None
    style_ppr = _ppr("9")
    assert resolve([None, style_ppr], numbering, "Clause2") == ("9", 1)
    assert resolve([None, style_ppr]) == ("9", 0)
