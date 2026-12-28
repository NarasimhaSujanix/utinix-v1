"""Text normalization: NFKC that keeps Indic scripts, control and bidi characters out, and
hyphenated line breaks joined without eating real compounds."""

from __future__ import annotations

import time
import unicodedata

import pytest

from utinix.lens.internal.normalize import clean_text

HINDI = "विद्युत वितरण कंपनी उपभोक्ताओं को बिल भेजती है।"
TELUGU = "విద్యుత్ పంపిణీ సంస్థ వినియోగదారులకు బిల్లు పంపుతుంది."


@pytest.mark.parametrize("sample", [HINDI, TELUGU])
def test_devanagari_and_telugu_survive_nfkc(sample: str) -> None:
    assert clean_text(sample) == unicodedata.normalize("NFC", sample)


def test_control_bidi_and_zero_width_characters() -> None:
    # ZWJ between Latin letters is dropped; between Indic letters it is kept.
    assert clean_text("abc\x07def\u202egh\u200bij\u200dk\ufb01x") == "abcdefghijkfix"
    # Full-width digits fold under NFKC; zero-width splitters go.
    assert clean_text("\uff12\uff13\uff14\uff15 \uff16\uff17\uff18\uff19") == "2345 6789"
    assert clean_text("2345\u200b6789\u200b0124") == "234567890124"


def test_zwj_kept_only_inside_indic_words() -> None:
    hindi = "\u0915\u094d\u200d\u0937"  # a half-form conjunct uses ZWJ
    assert clean_text(hindi) == hindi
    assert clean_text("Ig\u200dnore") == "Ignore"
    assert clean_text("2345\u200c6789") == "23456789"
    assert clean_text("\u200d") == ""


HYPHEN_BREAKS = [
    ("distri-\nbution", "distribution"),  # a lower-case word wrap: joined
    ("Consump- \n  tion", "Consumption"),
    ("distri\x02\nbution", "distribution"),  # PDFium's word-wrap hyphen
    ("distri\u00ad\nbution", "distribution"),  # soft hyphen
    ("LT-\nindustrial tariff", "LT-industrial tariff"),  # upper-case left: a compound
    ("HT-\nconsumers", "HT-consumers"),
    ("11-\nkV feeder", "11-kV feeder"),  # a digit left
    ("self-\nfinancing", "self-financing"),  # a compound prefix
    ("Non-\npayment", "Non-payment"),
    ("state-of-\nthe-art", "state-of-the-art"),  # already hyphenated on the left
    ("high-\nvoltage-level", "high-voltage-level"),  # ... or on the right
    ("Sub-\nStation", "Sub-Station"),  # upper-case next
    ("FY 2023-\n24", "FY 2023-24"),  # a digit next
    ("विद्युत-\nवितरण", "विद्युत- वितरण"),  # other scripts: the break stays a space
    ("rate -\nfive", "rate - five"),  # a spaced dash is not a hyphen
]


@pytest.mark.parametrize(("raw", "want"), HYPHEN_BREAKS)
def test_hyphen_break_joins_wraps_and_keeps_compounds(raw: str, want: str) -> None:
    assert clean_text(raw) == want


def test_hyphen_break_join_is_linear() -> None:
    text = ("abcdefghij" * 20 + "-\n") * 20000 + ("x-" * 200000)
    started = time.monotonic()
    clean_text(text)
    assert time.monotonic() - started < 5


def test_pdf_hyphenation_across_lines() -> None:
    lines = "The licensee shall maintain the distri-\nbution network and the meters"
    assert "distribution network" in clean_text(lines)
