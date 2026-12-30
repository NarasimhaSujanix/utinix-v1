"""Shield's language registry: 22 scheduled languages plus English (ADR 0034)."""

from __future__ import annotations

import pytest

from utinix.shield.internal import languages
from utinix.shield.internal.prepare import guess_language, prepare

SCHEDULED_22 = {
    "as", "bn", "brx", "doi", "gu", "hi", "kn", "ks", "kok", "mai", "ml",
    "mni", "mr", "ne", "or", "pa", "sa", "sat", "sd", "ta", "te", "ur",
}  # fmt: skip


def test_the_registry_is_the_22_scheduled_languages_and_english() -> None:
    assert languages.SCHEDULED == SCHEDULED_22
    assert set(languages.BY_CODE) == SCHEDULED_22 | {"en"}


def test_candidates_go_from_the_exact_code_to_the_fallback_to_english() -> None:
    assert languages.candidates("or-Latn") == ["or-Latn", "or", "en"]
    assert languages.candidates("mai") == ["mai", "hi", "en"]
    assert languages.candidates("sat") == ["sat", "en"]
    assert languages.candidates(None) == ["en"]
    assert languages.candidates("fr") == ["fr", "en"]


def test_pick_uses_the_fallback_language_before_english() -> None:
    texts = {"en": "english", "hi": "hindi", "ur": "urdu"}
    assert [languages.pick(texts, c) for c in ("doi", "ks", "kok", "hi-Latn")] == [
        "hindi",
        "urdu",
        "english",
        "hindi",
    ]


def test_every_fallback_is_a_registry_language_with_no_fallback_of_its_own() -> None:
    for lang in languages.LANGUAGES:
        if lang.fallback:
            assert languages.BY_CODE[lang.fallback].fallback is None


def _chars(*codepoints: int) -> str:
    return "".join(map(chr, codepoints))


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("मेरा बिल ज़्यादा क्यों है", "hi"),
        ("माझे बिल किती आहे", "mr"),
        ("मेरो बिल कति छ", "ne"),
        ("हमर बिल कोना अछि", "mai"),
        ("म्हजें बील कित्याक चड आसा", "kok"),
        ("मम विद्युत् देयकं किम् अस्ति", "sa"),
        ("আমার বিল বেশি কেন", "bn"),
        ("মোৰ বিল বেছি কিয়", "as"),
        ("ମୋ ବିଲ୍ କାହିଁକି ଅଧିକ", "or"),
        ("என் பில் ஏன் அதிகம்", "ta"),
        ("నా బిల్లు ఎందుకు ఎక్కువ", "te"),
        ("ನನ್ನ ಬಿಲ್ ಏಕೆ ಹೆಚ್ಚು", "kn"),
        ("എന്റെ ബിൽ എന്തുകൊണ്ട് കൂടുതൽ", "ml"),
        ("મારું બિલ કેમ વધારે છે", "gu"),
        ("ਮੇਰਾ ਬਿੱਲ ਜ਼ਿਆਦਾ ਕਿਉਂ ਹੈ", "pa"),
        ("میرا بل زیادہ کیوں ہے", "ur"),
        ("منهنجو بل " + _chars(0x06AA, 0x064A, 0x062A, 0x0631, 0x0648), "sd"),
        ("بل " + _chars(0x06A9, 0x06C4, 0x062A, 0x06BE), "ks"),
        (_chars(0x1C5F, 0x1C62, 0x1C5F, 0x1C5C) + " " + _chars(0x1C75, 0x1C64, 0x1C5E), "sat"),
        (_chars(0xABD1, 0xABE9, 0xABD2, 0xABE4) + " " + _chars(0xABD5, 0xABE4, 0xABDC), "mni"),
        ("mera bill kyun zyada hai", "hi-Latn"),
        ("amar bill keno eto beshi, ki hobe", "bn-Latn"),
        ("mora bill kahinki eta adhika, kemiti dekhibi", "or-Latn"),
        ("ennoda bill enna ivlo irukku", "ta-Latn"),
        ("How many earned leaves do I get?", "en"),
        ("12345", "und"),
    ],
)
def test_script_and_common_words_guess_all_23_languages(text: str, code: str) -> None:
    assert guess_language(prepare(text)).code == code


@pytest.mark.parametrize(
    "text",
    [
        "The tame horse had a long mane",
        "Kem and Mane are my neighbours",
        "Mala and Kasa paid the bill",
        "Naan and enna",
        "Is the IDE enu?",
        "Amar and Hobe paid the bill for this month",
        "my head aches, ache",
    ],
)
def test_english_with_look_alike_words_stays_english(text: str) -> None:
    assert guess_language(prepare(text)).code == "en"


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Mera leave balance kya hai, please check and tell me how many days are left", "hi-Latn"),
        ("Mera bill kyun zyada aaya, please check karo and tell me the reason", "hi-Latn"),
        ("Mera leave balance check karo please", "hi-Latn"),
        ("amar electricity bill keno eto beshi hobe, please check the meter", "bn-Latn"),
        ("mera bill kitna hai, can you check it for me", "hi-Latn"),
        ("Is my bill paid? nahi hua kya", "hi-Latn"),
    ],
)
def test_code_mixed_romanised_text_keeps_its_language(text: str, code: str) -> None:
    """#617 review: code-mixed Hinglish was guessed as English once English words outnumbered
    the cue words, so the user got the English refusal and handover."""
    assert guess_language(prepare(text)).code == code


_MAIN_HINGLISH = frozenset(
    {"hai", "hain", "nahi", "kya", "mera", "meri", "mujhe", "kyun", "karo", "kaise", "batao", "aur"}
)


@pytest.mark.parametrize(
    "text",
    [
        "mera bill kitna hai can you check it for me",
        "Is my bill paid? nahi hua kya",
        "What is my leave balance? kya pata, mujhe batao",
        "The meter reading was wrong and the bill is high, kya karo",
        "please check my bill aur meter, it is not right, kaise hoga",
        "Kya the bill for this month is paid or nahi",
    ],
)
def test_two_hinglish_cue_words_still_decide_hindi_as_on_main(text: str) -> None:
    """#617 review: main's rule was two Hinglish cue words -> hi-Latn, with no English-word guard.
    Hinglish cue words are not English look-alikes, so the registry must not take that away."""
    assert len(set(text.lower().split()) & _MAIN_HINGLISH) >= 2  # main said hi-Latn
    assert guess_language(prepare(text)).code == "hi-Latn"


def test_pick_needs_an_english_text() -> None:
    with pytest.raises(KeyError):
        languages.pick({"hi": "hindi"}, "or")


def test_one_common_word_is_not_enough_to_leave_the_script_default() -> None:
    assert guess_language(prepare("मेरा बिल आहे")).code == "hi"
