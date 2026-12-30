"""Tier-0 ingress masking (CH-33): identifiers are masked and nothing remains to unmask (I-6).

All numbers here are synthetic. The Aadhaar values are Verhoeff-valid test numbers.
"""

from __future__ import annotations

import re

import pytest

from utinix.contracts.text import MaskedText
from utinix.shield.api import Tier0Masker, mask, mask_with_report
from utinix.shield.fakes import FakeMasker
from utinix.shield.internal.tier0 import verhoeff_valid
from utinix.shield.ports import IdentifierKind, Masker

AADHAAR = "234123412346"
DEVANAGARI = str.maketrans("0123456789", "".join(chr(0x0966 + d) for d in range(10)))
BENGALI = str.maketrans("0123456789", "".join(chr(0x09E6 + d) for d in range(10)))
K = IdentifierKind

MASKED = [
    (f"Aadhaar {AADHAAR}", K.AADHAAR, "XXXX XXXX 2346"),
    ("Aadhaar 2341 2341 2346 for leave", K.AADHAAR, "XXXX XXXX 2346"),
    ("aadhaar 4987-6543-2102", K.AADHAAR, "XXXX XXXX 2102"),
    (f"Aadhaar {AADHAAR.translate(DEVANAGARI)}", K.AADHAAR, "XXXX XXXX 2346"),
    ("call 9876543210", K.PHONE, "XXXXXX3210"),
    ("call +91 98765 43210", K.PHONE, "XXXXXX3210"),
    ("call +91-9876543210", K.PHONE, "XXXXXX3210"),
    ("call 09876543210", K.PHONE, "XXXXXX3210"),
    ("call 987 654 3210", K.PHONE, "XXXXXX3210"),
    ("call 98765\u200b43210", K.PHONE, "XXXXXX3210"),
    # Wider separators and labels typed without a space (audit 2026-12-17, #93).
    ("Aadhaar 2341  2341  2346", K.AADHAAR, "XXXX XXXX 2346"),
    ("aadhaar 2341.2341.2346", K.AADHAAR, "XXXX XXXX 2346"),
    (f"Aadhaar{AADHAAR}", K.AADHAAR, "XXXX XXXX 2346"),
    ("Mob9876543210", K.PHONE, "XXXXXX3210"),
    ("phone_9876543210", K.PHONE, "XXXXXX3210"),
    ("call 98765-43210", K.PHONE, "XXXXXX3210"),
    ("consumer 51-0000012345", K.CONSUMER_NUMBER, "XXXXXXXX2345"),
    # #93's own sample is not Verhoeff-valid; the label alone still masks it as an Aadhaar.
    ("Aadhaar 1234  5678  9012", K.AADHAAR, "XXXX XXXX 9012"),
    ("phone 98765.43210", K.PHONE, "XXXXXX3210"),
    (f"phone {'9876543210'.translate(BENGALI)}", K.PHONE, "XXXXXX3210"),
    ("consumer no 1234567890", K.CONSUMER_NUMBER, "XXXXXX7890"),
    ("consumer id 123456789", K.CONSUMER_NUMBER, "XXXXX6789"),
    ("LPMT 123456789", K.CONSUMER_NUMBER, "XXXXX6789"),
    ("consumer account no 123456789", K.CONSUMER_NUMBER, "XXXXX6789"),
    ("উপভোক্তা নং ১২৩৪৫৬৭৮৯", K.CONSUMER_NUMBER, "XXXXX6789"),
    ("customer id 12345678901", K.CONSUMER_NUMBER, "XXXXXXX8901"),
    ("நுகர்வோர் 1234567890", K.CONSUMER_NUMBER, "XXXXXX7890"),
    ("வாடிக்கையாளர் எண் 123456789", K.CONSUMER_NUMBER, "XXXXX6789"),
    ("వినియోగదారులు 1234567890", K.CONSUMER_NUMBER, "XXXXXX7890"),
    ("ಗ್ರಾಹಕ 123456789", K.CONSUMER_NUMBER, "XXXXX6789"),
    ("ഉപഭോക്താവ് 1234567890", K.CONSUMER_NUMBER, "XXXXXX7890"),
    ("PAN ABCPE1234F", K.PAN, "XXXXX1234X"),
    ("pan abcpe1234f", K.PAN, "XXXXX1234X"),
    ("account number 123456789", K.BANK_ACCOUNT, "XXXXX6789"),
    ("123456789 is my account number", K.BANK_ACCOUNT, "XXXXX6789"),
    ("bank a/c 1234567890", K.BANK_ACCOUNT, "XXXXXX7890"),
    ("a/c 12345678901234", K.BANK_ACCOUNT, "XXXXXXXXXX1234"),
    ("வங்கி கணக்கு 123456789", K.BANK_ACCOUNT, "XXXXX6789"),
    ("బ్యాంకు ఖాతా 123456789", K.BANK_ACCOUNT, "XXXXX6789"),
    ("ಬ್ಯಾಂಕ್ ಖಾತೆ 123456789", K.BANK_ACCOUNT, "XXXXX6789"),
    ("ബാങ്ക് അക്കൗണ്ട് 123456789", K.BANK_ACCOUNT, "XXXXX6789"),
    (f"typo {AADHAAR[:-1]}7", K.CONSUMER_NUMBER, "XXXXXXXX2347"),
    ("ref 1234567890123456789012", K.LONG_NUMBER, "X" * 18 + "9012"),
]


@pytest.mark.parametrize(("text", "kind", "expected"), MASKED)
def test_identifier_is_masked_and_counted(text: str, kind: IdentifierKind, expected: str) -> None:
    report = mask_with_report(text)
    assert expected in report.text.value
    assert dict(report.counts) == {kind: 1}
    assert re.search(r"[0-9]{5}", report.text.value) is None, "a long digit run survived"


@pytest.mark.parametrize(
    "cue",
    [
        "account",
        "खाता",
        "ব্যাংক",
        "வங்கி",
        "బ్యాంకు",
        "ಬ್ಯಾಂಕ್",
        "ബാങ്ക്",
        "ਬੈਂਕ",
        "બેંક",
        "ବ୍ୟାଙ୍କ",
        "বেংক",
        "बँक",
        "बैंक",
        "بينڪ",
        "بینک",
        "حساب",
        "बॅंक",
        "ᱵᱮᱝᱠ",
    ],
)
def test_bank_cues_in_major_languages(cue: str) -> None:
    report = mask_with_report(f"{cue} 123456789")
    assert report.text.value == f"{cue} XXXXX6789"
    assert dict(report.counts) == {K.BANK_ACCOUNT: 1}


@pytest.mark.parametrize(
    "cue",
    [
        "consumer",
        "उपभोक्ता",
        "গ্রাহক",
        "நுகர்வோர்",
        "వినియోగదారులు",
        "ಗ್ರಾಹಕ",
        "ഉപഭോക്താവ്",
        "ਗ੍ਰਾਹਕ",
        "ગ્રાહક",
        "ଗ୍ରାହକ",
        "ভোক্তা",
        "صارف",
        "ᱩᱯᱵᱷᱳᱜᱤᱭᱟᱹ",
    ],
)
def test_consumer_cues_in_major_languages(cue: str) -> None:
    report = mask_with_report(f"{cue} 123456789")
    assert report.text.value == f"{cue} XXXXX6789"
    assert dict(report.counts) == {K.CONSUMER_NUMBER: 1}


@pytest.mark.parametrize(
    ("cue", "kind"),
    [
        ("khatta", K.BANK_ACCOUNT),
        ("byank", K.BANK_ACCOUNT),
        ("vangi", K.BANK_ACCOUNT),
        ("byanku", K.BANK_ACCOUNT),
        ("byanka", K.BANK_ACCOUNT),
        ("banku", K.BANK_ACCOUNT),
        ("khatu", K.BANK_ACCOUNT),
        ("khate", K.BANK_ACCOUNT),
        ("hisap", K.BANK_ACCOUNT),
        ("khathe", K.BANK_ACCOUNT),
        ("akkount", K.BANK_ACCOUNT),
        ("khatem", K.BANK_ACCOUNT),
        ("akount", K.BANK_ACCOUNT),
        ("upbhokta", K.CONSUMER_NUMBER),
        ("grahak", K.CONSUMER_NUMBER),
        ("grahok", K.CONSUMER_NUMBER),
        ("konsiumar", K.CONSUMER_NUMBER),
        ("nugarvor", K.CONSUMER_NUMBER),
        ("vadikkaiyar", K.CONSUMER_NUMBER),
        ("viniyogadarulu", K.CONSUMER_NUMBER),
        ("kastamar", K.CONSUMER_NUMBER),
        ("grahaka", K.CONSUMER_NUMBER),
        ("balakedara", K.CONSUMER_NUMBER),
        ("upabhoktavu", K.CONSUMER_NUMBER),
        ("upbhogta", K.CONSUMER_NUMBER),
        ("bhokta", K.CONSUMER_NUMBER),
        ("saraf", K.CONSUMER_NUMBER),
        ("upbhogiya", K.CONSUMER_NUMBER),
    ],
)
def test_romanized_cues_in_code_mixed_numbers(cue: str, kind: IdentifierKind) -> None:
    report = mask_with_report(f"{cue} 123456789")
    assert report.text.value == f"{cue} XXXXX6789"
    assert dict(report.counts) == {kind: 1}


def test_several_identifiers_in_one_message() -> None:
    report = mask_with_report(f"Aadhaar {AADHAAR}, mobile +91 98765 43210, PAN ABCPE1234F")
    assert report.text.value == "Aadhaar XXXX XXXX 2346, mobile XXXXXX3210, PAN XXXXX1234X"
    assert dict(report.counts) == {K.AADHAAR: 1, K.PHONE: 1, K.PAN: 1}
    assert report.total == 3


@pytest.mark.parametrize(
    "text",
    [
        "Leave rules from circular 2026/45 dated 15-12-2026",
        "Bill of Rs 1,250.50 due; bill number 12345678",
        "Meter MTR12349921, IFSC SBIN0001234, GSTIN 22AAAAA0000A1Z5",
        "Tariff slab LT-D 0-100 units",
        "Energy charge Rs 6.50 per kWh from 01.04.2026, version 2.4.1",
        "IS 3043:2018 clause 4.2; circular C-17/2025",
    ],
)
def test_ordinary_text_is_unchanged(text: str) -> None:
    report = mask_with_report(text)
    assert report.text.value == text
    assert report.total == 0


@pytest.mark.parametrize("number", [AADHAAR, "498765432102", "712345678908"])
def test_verhoeff_accepts_valid_and_rejects_one_digit_change(number: str) -> None:
    assert verhoeff_valid(number)
    assert not verhoeff_valid(number[:-1] + str((int(number[-1]) + 1) % 10))
    assert not verhoeff_valid(number[1] + number[0] + number[2:])


def test_reprs_never_show_the_text() -> None:
    report = mask_with_report(f"leave for Aadhaar {AADHAAR}")
    assert "leave" not in repr(report)
    assert "2346" not in repr(report)


def test_masker_port_implementations_agree() -> None:
    fake = FakeMasker()
    assert isinstance(fake, Masker)
    assert isinstance(Tier0Masker(), Masker)
    maskers: list[Masker] = [Tier0Masker(), fake]
    text = f"Aadhaar {AADHAAR} and consumer no 1234567890"
    expected = mask(text)
    assert expected == MaskedText("Aadhaar XXXX XXXX 2346 and consumer no XXXXXX7890")
    assert all(masker.mask(text) == expected for masker in maskers)
    assert fake.calls == 1
