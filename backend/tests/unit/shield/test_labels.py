"""Labelled identifiers, Indic labels, mobile layouts and glued forms (#93, I-6).

Ported from the hybrid pipeline's masking tests. Shield's masks keep the last four digits
(``XXXX XXXX 0124``), so "nothing leaks" means the original value is gone and no run of five
or more digits is left, not that no digit is left. All numbers are synthetic.
"""

from __future__ import annotations

import re
import time

import pytest

from utinix.shield.api import mask_with_report
from utinix.shield.internal.tier0 import identifier_spans, verhoeff_valid


def scrub(text: str) -> tuple[str, int]:
    """The masked text and the count of identifiers masked in it."""
    report = mask_with_report(text)
    return report.text.value, sum(report.counts.values())


def spans(text: str) -> int:
    return len(identifier_spans(text))


def no_long_digits(masked: str) -> bool:
    return re.search(r"[0-9]{5}", masked) is None


MASKED = [
    "Aadhaar 2345 6789 0124",
    "Aadhaar 2345 - 6789 - 0124",
    "Aadhaar 2345/6789/0124",
    "Aadhaar 2345_6789_0124",
    "Aadhaar: 2345\u20136789\u20130124",  # en dash, what Word autocorrects " - " into
    "Aadhaar 2345\u20146789\u20140124",  # em dash
    "Aadhaar 2345.6789.0124",
    "Aadhaar 234567890124",
    "Mobile 98765 - 43210",
    "Mobile (+91) 98765-43210",
    "Mobile +91.98765.43210",
    "Mobile +91 98765 43210",
    "Phone 98765 43210",
    "Call 987 654 3210",
    "Mobile 09876543210",
    "Consumer No: 12345678",
    "Service Connection No. 1234 5678 90",
    "TNEB consumer 09-123-4567",
    "USC No 1234567890",
    "SC No. 1234567",
    "CA No: 1234-5678-90",
    "K No 210123456789",
    "Account No. 0012 3456 7890",
    "Service No: 12/3456/789",
    "12-3456789012",
    "PAN abcpe 1234 f",
    "PAN: ABCPE-1234-F",
    "ABCPE1234F",
]


@pytest.mark.parametrize("raw", MASKED)
def test_identifier_formats_are_masked(raw: str) -> None:
    masked, hits = scrub(raw)
    assert hits == 1, (raw, masked)
    assert "X" in masked
    assert no_long_digits(masked), (raw, masked)


@pytest.mark.parametrize(
    "raw",
    [
        "\u0906\u0927\u093e\u0930 2345 6789 0125",  # Hindi "Aadhaar" label, bad check digit
        "\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e \u0938\u0902\u0916\u094d\u092f\u093e"
        " 12345678",  # Hindi "consumer number"
        "UID 2345 6789 0125",
        "\u0968\u0969\u096a\u096b \u096c\u096d\u096e\u096f \u0966\u0967\u0968\u096a",  # Devanagari
    ],
)
def test_identifier_labels_and_digits_in_indic_scripts(raw: str) -> None:
    masked, hits = scrub(raw)
    assert hits == 1, raw
    assert "X" in masked
    assert "6789" not in masked
    assert "12345678" not in masked


LABELLED_0_OR_1 = [
    "Aadhaar 1234 5678 9012", "UID 1234 5678 9012", "Aadhaar 1234-5678-9012",
    "Aadhaar 0123 4567 8901", "\u0906\u0927\u093e\u0930 1234 5678 9012",
    "Aadhaar no: 1 2 3 4 5 6 7 8 9 0 1 2", "AadhaarNo123456789012", "UID:012345678901",
]  # fmt: skip


@pytest.mark.parametrize("raw", LABELLED_0_OR_1)
def test_labelled_aadhaar_starting_0_or_1_is_masked(raw: str) -> None:
    masked, hits = scrub(raw)
    assert hits == 1, masked
    assert no_long_digits(masked), masked
    assert "5678" not in masked
    assert "4567" not in masked


def test_aadhaar_needs_its_checksum_or_a_label() -> None:
    assert verhoeff_valid("234567890124")
    assert not verhoeff_valid("234567890125")
    assert scrub("Reference 2345 6789 0125 filed")[1] == 0  # bad check digit, no label
    assert scrub("Aadhaar 2345 6789 0125 filed")[1] == 1  # mistyped, but labelled
    assert scrub("Reference 2345 6789 0124 filed")[1] == 1  # valid check digit, no label


LABELS_5A = [
    "IVRS 1234567", "IVRS: 1234567", "IVRS No: 1234567", "IVRS number 1234567",
    "Consumer Ref 1234567", "Consumer Reference No: 1234567", "S C No 1234567",
    "Conn No 1234567", "SCNO 1234567",
    "उपभोक्ता सं. 1234567", "उपभोक्ता संख्या: 1234567", "उपभोक्ता क्रमांक 1234567",
    "उपभोक्ता नं. 1234567", "सेवा संख्या 1234567", "सर्विस नंबर: 1234567",
    "ग्राहक क्रमांक 1234567", "कनेक्शन नंबर 1234567",
    "సర్వీస్ నంబర్: 1234567", "సర్వీసు నంబర్ 1234567", "సర్వీస్ నెం. 1234567",
    "వినియోగదారు సంఖ్య 1234567", "వినియోగదారుని నంబరు 1234567", "కన్స్యూమర్ నంబర్ 1234567",
    "కనెక్షన్ నంబర్ 1234567",
]  # fmt: skip


@pytest.mark.parametrize("raw", LABELS_5A)
def test_ivrs_abbreviations_and_indic_labels_mask(raw: str) -> None:
    out, count = scrub(raw)
    assert count == 1, out
    assert "1234567" not in out


SEPARATORS_5A = [
    "Consumer No:: 12345678", "Consumer No.:- 12345678", "Consumer No : 12345678",
    "Consumer No.:12345678", "Consumer No ; 12345678", "Consumer No | 12345678",
    "Consumer No = 12345678", "Consumer No => 12345678", "Consumer No :: '12345678'",
    "Consumer No is 12345678", "Consumer No (USC) :- 12345678", 'consumer_no": "12345678"',
    "<consumer_no>12345678</consumer_no>",
]  # fmt: skip


@pytest.mark.parametrize("raw", SEPARATORS_5A)
def test_any_short_separator_run_between_label_and_value(raw: str) -> None:
    out, count = scrub(raw)
    assert count == 1, out
    assert "12345678" not in out


def test_label_with_long_whitespace_or_punctuation_runs_stays_linear() -> None:
    for tail in (" " * 20000 + "x", "\t" * 20000 + "x", ":" * 20000 + "1234567"):
        for label in ("consumer", "service connection", "Consumer No.", "consumer_no"):
            started = time.monotonic()
            scrub(label + tail)
            assert time.monotonic() - started < 5.0, (label, tail[:3])


def test_a_glued_twelve_digit_run_needs_the_aadhaar_checksum() -> None:
    bad = next(f"23456789012{d}" for d in "0123456789" if not verhoeff_valid(f"23456789012{d}"))
    assert scrub(f"ab{bad}") == (f"ab{bad}", 0)
    assert scrub("ab234567890124")[1] == 1


def test_glued_detectors_stay_linear() -> None:
    for text in ("Mob" * 200_000, "PAN" * 200_000, "a9" * 300_000, "ab12" * 150_000,
                 "f" * 500_000 + "9876543210"):  # fmt: skip
        started = time.monotonic()
        scrub(text)
        assert time.monotonic() - started < 15.0, text[:8]


def test_ten_digits_inside_a_hash_stay_unless_a_label_is_near() -> None:
    digest = "ab" * 4 + "9876543210" + "cd" * 12  # 42 hex characters
    assert scrub(digest) == (digest, 0)
    assert scrub("sha256:" + digest) == ("sha256:" + digest, 0)
    assert scrub("Mobile: " + digest)[1] == 1  # a label wins: when unsure, mask
