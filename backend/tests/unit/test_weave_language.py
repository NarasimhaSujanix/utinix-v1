"""Language detection used to pin an answer's language to the question's (#76)."""

from __future__ import annotations

import pytest

from utinix.weave import LANGUAGE_NAMES, detect_language


def test_an_english_sentence_is_english() -> None:
    assert detect_language("How often is an aluminium ladder inspected?") == "en"


def test_a_hindi_question_in_devanagari_is_hindi() -> None:
    """#76: this exact kind of question used to come back in Hindi from an English prompt.

    The answer side must pin itself to the question's script so the two match.
    """
    assert detect_language("एल्युमीनियम सीढ़ी का निरीक्षण कितनी बार होता है?") == "hi"


def test_a_tamil_question_is_tamil() -> None:
    assert detect_language("மின்சாரக் கட்டணம் என்ன?") == "ta"


def test_a_short_stray_word_does_not_flip_english() -> None:
    """A single inline Hindi word in an English sentence keeps the sentence English.

    Staff often paste a two-word heading (``बिजली शुल्क``) into an otherwise English
    question; the detector should not flip the whole sentence's language on that.
    """
    assert detect_language("What is the बिल charge?") == "en"


def test_many_hindi_characters_outweigh_a_few_english() -> None:
    """A question that is mostly Hindi with an English acronym is Hindi."""
    assert detect_language("DTR का भार वितरण कैसे होता है?") == "hi"


def test_empty_and_whitespace_are_english() -> None:
    assert detect_language("") == "en"
    assert detect_language("   \n\t  ") == "en"


def test_every_language_has_a_name() -> None:
    """Every code the detector can return names a language in English (for the prompt)."""
    for code in ("hi", "ta", "te", "kn", "ml", "bn", "gu", "or", "pa", "en"):
        assert code in LANGUAGE_NAMES
        assert LANGUAGE_NAMES[code]


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        ("কোন নিয়ম আছে?", "bn"),
        ("ਬਿਜਲੀ ਦਾ ਖਰਚਾ ਕੀ ਹੈ?", "pa"),
        ("વિદ્યુત બિલ શું છે?", "gu"),
        ("ବିଜୁଳି ଦର କ'ଣ?", "or"),
        ("ವಿದ್ಯುತ್ ಶುಲ್ಕ ಏನು?", "kn"),
        ("വൈദ്യുതി നിരക്ക് എന്താണ്?", "ml"),
        ("విద్యుత్ ఛార్జీ ఎంత?", "te"),
    ],
)
def test_other_indic_scripts_route_to_their_language(sample: str, expected: str) -> None:
    assert detect_language(sample) == expected
