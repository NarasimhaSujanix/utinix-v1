"""The 23 scheduled-language codes and OCR script coverage (ADR 0034, #611).

Lens keeps its own copy of the language table (module walls forbid importing Shield). This test
is the copy's spec: the 22 Eighth-Schedule languages and English, the script each is written in,
and which scripts the OCR routes read. The README coverage table is not read here: a change to
one must be made in the other by hand. It pins the table through the public surface, so it holds
whatever the internal layout is.
"""

from __future__ import annotations

import pytest

from utinix.lens.internal.docir import DocBlock, DocKind
from utinix.lens.internal.model import PageRoute
from utinix.lens.internal.ocr_quality import (
    KNOWN_LANGUAGES,
    READABLE_SCRIPTS,
    ROUTE_SCRIPTS,
    judge_page,
    readable_scripts,
    script_of,
    unreadable_hint_scripts,
)

# The 22 languages of the Eighth Schedule of the Constitution, and English (ADR 0034), each with
# the script its native text is written in. Written out so the test fails if a code is dropped.
SCHEDULED_LANGUAGES: dict[str, str] = {
    "as": "bengali",  # Assamese
    "bn": "bengali",  # Bengali
    "brx": "devanagari",  # Bodo
    "doi": "devanagari",  # Dogri
    "en": "latin",  # English
    "gu": "gujarati",  # Gujarati
    "hi": "devanagari",  # Hindi
    "kn": "kannada",  # Kannada
    "ks": "arabic",  # Kashmiri (Perso-Arabic)
    "kok": "devanagari",  # Konkani
    "mai": "devanagari",  # Maithili
    "ml": "malayalam",  # Malayalam
    "mni": "meetei_mayek",  # Manipuri (Meitei)
    "mr": "devanagari",  # Marathi
    "ne": "devanagari",  # Nepali
    "or": "oriya",  # Odia
    "pa": "gurmukhi",  # Punjabi
    "sa": "devanagari",  # Sanskrit
    "sat": "ol_chiki",  # Santali
    "sd": "arabic",  # Sindhi (Perso-Arabic)
    "ta": "tamil",  # Tamil
    "te": "telugu",  # Telugu
    "ur": "arabic",  # Urdu
}

# One letter of each script, to check `script_of` names it (not for reading quality).
REPRESENTATIVE: dict[str, str] = {
    "latin": "A",
    "arabic": "\u0627",  # arabic letter alef
    "devanagari": "\u0915",  # क
    "bengali": "\u0985",  # অ
    "gurmukhi": "\u0a05",  # ਅ
    "gujarati": "\u0a85",  # અ
    "oriya": "\u0b05",  # ଅ
    "tamil": "\u0b85",  # அ
    "telugu": "\u0c05",  # అ
    "kannada": "\u0c85",  # ಅ
    "malayalam": "\u0d05",  # അ
    "ol_chiki": "\u1c5a",  # ᱚ
    "meetei_mayek": "\uabc0",  # ꯀ
}

LITE, VLM = PageRoute.OCR_LITE, PageRoute.OCR_VLM


def test_all_twenty_three_codes_are_known() -> None:
    """Exactly the Eighth-Schedule languages and English are codes the script check understands."""
    assert len(SCHEDULED_LANGUAGES) == 23
    assert frozenset(SCHEDULED_LANGUAGES) == KNOWN_LANGUAGES


@pytest.mark.parametrize(("code", "script"), sorted(SCHEDULED_LANGUAGES.items()))
def test_each_code_maps_to_its_script(code: str, script: str) -> None:
    """Line OCR reads only Latin, so a non-Latin code is unreadable by it and the script that
    comes back pins the code -> script binding. A Latin code (English) is readable, so empty."""
    expected = frozenset[str]() if script == "latin" else frozenset({script})
    assert unreadable_hint_scripts((code,), (LITE,)) == expected


def test_every_scheduled_script_is_recognised() -> None:
    """`script_of` names each script a scheduled language is written in, the two new ones too."""
    for script in set(SCHEDULED_LANGUAGES.values()):
        assert script in REPRESENTATIVE, script
        assert script_of(REPRESENTATIVE[script]) == script


def test_readable_scripts_are_only_what_a_route_reads() -> None:
    """Every readable script is read by some route, and no route reads Santali or Manipuri."""
    assert (
        frozenset(script for scripts in ROUTE_SCRIPTS.values() for script in scripts)
        == READABLE_SCRIPTS
    )
    assert "ol_chiki" not in READABLE_SCRIPTS
    assert "meetei_mayek" not in READABLE_SCRIPTS


def test_line_ocr_reads_only_latin() -> None:
    """The line reader (PP-OCRv5) is reliable only for Latin and digits; it gets Devanagari and
    Odia wrong (docs/lens/ocr-accuracy-synthetic.md)."""
    assert ROUTE_SCRIPTS[LITE] == frozenset({"latin"})


def test_readable_scripts_follows_the_deployed_routes() -> None:
    assert readable_scripts(()) == frozenset()
    assert readable_scripts((LITE,)) == frozenset({"latin"})
    assert readable_scripts((LITE, VLM)) == READABLE_SCRIPTS


@pytest.mark.parametrize(
    ("hints", "routes", "unreadable"),
    [
        (("hi", "en"), (LITE, VLM), frozenset[str]()),  # Devanagari and Latin are read
        (("or",), (VLM,), frozenset[str]()),  # Odia is read (poorly, but read) by the vision model
        (("sat",), (LITE, VLM), frozenset({"ol_chiki"})),  # Santali: no engine reads Ol Chiki
        (("mni", "en"), (LITE, VLM), frozenset({"meetei_mayek"})),  # Manipuri: no Meetei Mayek
        (("hi", "sat", "mni"), (LITE, VLM), frozenset({"ol_chiki", "meetei_mayek"})),
        (("hi",), (LITE,), frozenset({"devanagari"})),  # line OCR alone cannot read Hindi
        ((), (LITE, VLM), frozenset[str]()),  # no hint, no expectation
    ],
)
def test_unreadable_hint_scripts(
    hints: tuple[str, ...], routes: tuple[PageRoute, ...], unreadable: frozenset[str]
) -> None:
    assert unreadable_hint_scripts(hints, frozenset(routes)) == unreadable


@pytest.mark.parametrize(
    ("code", "letter"), [("mni", "\u0985"), ("sd", "\u0915"), ("ks", "\u0915")]
)
def test_a_page_in_a_languages_second_script_is_not_foreign(code: str, letter: str) -> None:
    page = [DocBlock("b", 1, 0, DocKind.PARAGRAPH, " ".join([letter * 4, letter * 5] * 10))]
    assert judge_page(page, language_hints=(code, "en")).reason != "script_mismatch"
    assert judge_page(page, language_hints=("ta", "en")).reason == "script_mismatch"
