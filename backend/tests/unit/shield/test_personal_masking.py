"""Names, emails and addresses are masked in user text after a cue (CH-33, I-1); answers keep
the ones that come from documents."""

from __future__ import annotations

import re

import pytest

from utinix.shield.api import Shield, ShieldPorts, mask, mask_with_report
from utinix.shield.fakes import FakeClock, FakeDecisionSink
from utinix.shield.internal.personal import (
    _ADDRESS_CUES,  # pyright: ignore[reportPrivateUsage] - the cue table the tests must cover
)
from utinix.shield.ports import CheckContext, IdentifierKind, OutputRequest

K = IdentifierKind


@pytest.mark.parametrize(
    ("text", "expected", "counts"),
    [
        ("mail me at ravi.k@example.com", "mail me at [EMAIL]", {K.EMAIL: 1}),
        ("ravi9876543210@gmail.com", "[EMAIL]", {K.EMAIL: 1}),
        (
            "My name is Ravi Kumar and my bill is high",
            "My name is [NAME_1] and my bill is high",
            {K.NAME: 1},
        ),
        ("mera naam ravi kumar hai", "mera naam [NAME_1] hai", {K.NAME: 1}),
        ("myself Sunita Devi, consumer", "myself [NAME_1], consumer", {K.NAME: 1}),
        ("Name: Sunita Devi", "Name: [NAME_1]", {K.NAME: 1}),
        ("Shri A. K. Das, AE", "Shri [NAME_1], AE", {K.NAME: 1}),
        ("S/o Late Haren Das", "S/o [NAME_1]", {K.NAME: 1}),
        ("मेरा नाम रवि कुमार है", "मेरा नाम [NAME_1] है", {K.NAME: 1}),
        ("আমার নাম রবি দাস।", "আমার নাম [NAME_1]।", {K.NAME: 1}),
        (
            "my address is 12/3 Lake Road, Kolkata 700029",
            "my address is [ADDRESS]",
            {K.ADDRESS: 1},
        ),
        (
            "Vill: Rampur, P.O.: Kalna, Dist: Purba Bardhaman",
            "Vill: [ADDRESS], P.O.: [ADDRESS], Dist: [ADDRESS]",
            {K.ADDRESS: 3},
        ),
        ("Flat 4B, 27 Rash Behari Avenue", "Flat 4B, [ADDRESS]", {K.ADDRESS: 1}),
        ("shifted to Howrah - 711101", "shifted to [ADDRESS]", {K.ADDRESS: 1}),
        ("ঠিকানা: ১২ লেক রোড, কলকাতা", "ঠিকানা: [ADDRESS]", {K.ADDRESS: 1}),
        ("முகவரி - 12 ஏரி சாலை, சென்னை", "முகவரி - [ADDRESS]", {K.ADDRESS: 1}),
    ],
)
def test_personal_data_is_masked(text: str, expected: str, counts: dict[K, int]) -> None:
    report = mask_with_report(text)
    assert report.text.value == expected
    assert dict(report.counts) == counts


@pytest.mark.parametrize(
    "text",
    [
        "my name is wrong on the bill",
        "mera naam badalna hai",
        "Late Payment Surcharge applies",
        "please address the meter issue",
        "mujhe pata nahi kab bill aayega",
        "Total - 125000 for the quarter",
        "the email address: is not on my bill",
        "ঠিকানা কীভাবে বদলাব?",
        "முகவரி மாற்றுவது எப்படி?",
        "చిరునామా ఎలా మార్చాలి?",
        "ವಿಳಾಸ ಬದಲಾಯಿಸುವುದು ಹೇಗೆ?",
        "thikana kivabe bodlabo?",
        "mukavari epdi maathuradhu?",
    ],
)
def test_ordinary_text_is_not_masked(text: str) -> None:
    assert mask(text).value == text


def test_the_callers_own_name_is_kept_after_a_self_introduction() -> None:
    """#CH-33: a staff member who introduces themselves should see their name used, not masked.

    The exception is the caller's own verified Keystone name only (I-2), matched whole or by
    its first token, and only after a self-introduction cue.
    """
    assert mask("My name is Ajith", own_name="Ajith").value == "My name is Ajith"
    assert mask("my name is ajith", own_name="Ajith Kumar").value == "my name is ajith"
    assert mask("My name is Ajith Kumar", own_name="Ajith Kumar").value == "My name is Ajith Kumar"
    assert mask("myself Ajith, AE", own_name="Ajith").value == "myself Ajith, AE"
    assert mask("mera naam Ajith hai", own_name="Ajith").value == "mera naam Ajith hai"


def test_a_name_that_is_not_the_callers_is_still_masked() -> None:
    """#CH-33 / I-6: the exception can never reveal anyone else's name — a different name after
    the cue, an extra surname, or a titled third party are all still masked, and with no
    own-name (a dev principal or a document) every name is masked, exactly as before."""
    assert mask("My name is Narendra", own_name="Ajith").value == "My name is [NAME_1]"
    assert mask("My name is Ajith Sharma", own_name="Ajith Kumar").value == "My name is [NAME_1]"
    assert mask("Shri Ajith, AE", own_name="Ajith").value == "Shri [NAME_1], AE"
    assert mask("My name is Ajith").value == "My name is [NAME_1]"


def test_keeping_the_own_name_does_not_spare_other_identifiers() -> None:
    """#CH-33: even when the caller's own name is kept, numbers in the same message are masked."""
    out = mask("My name is Ajith, consumer 9876543210", own_name="Ajith").value
    assert out.startswith("My name is Ajith, consumer ")
    assert "9876543210" not in out
    assert "[NAME_1]" not in out


async def test_answers_keep_names_and_emails_from_documents() -> None:
    ports = ShieldPorts(FakeDecisionSink(), FakeClock(), internal_domains=frozenset({"example.in"}))
    shield = Shield(ports)
    answer = "Contact Shri A. K. Das at helpdesk@example.in or 9876543210."
    request = OutputRequest(CheckContext("r", "billing"), mask("whom to contact?"), answer)
    verdict = await shield.check_output(request)
    assert verdict.text == "Contact Shri A. K. Das at helpdesk@example.in or XXXXXX3210."


@pytest.mark.parametrize(
    "cue",
    [
        "my address is",
        "मेरा पता",
        "আমার ঠিকানা",
        "எனது முகவரி",
        "నా చిరునామా",
        "ನನ್ನ ವಿಳಾಸ",
        "എന്റെ വിലാസം",
        "ਮੇਰਾ ਪਤਾ",
        "મારું સરનામું",
        "ମୋ ଠିକଣା",
        "মোৰ ঠিকনা",
        "माझा पत्ता",
        "मेरो ठेगाना",
        "मम आवासः",
        "منهنجو پتو",
        "میرا پتہ",
        "मांय पत्तो",
        "हमार पता",
        "অইথিবা ঠিকানা",
        "ᱤᱧᱟᱜ ᱴᱷᱤᱠᱟᱱᱟ",
    ],
)
def test_address_cues_with_english_numbers(cue: str) -> None:
    report = mask_with_report(f"send to {cue} 12 Lake Road, Testcity phone 9876543210")
    assert report.text.value == f"send to {cue} [ADDRESS] phone XXXXXX3210"
    assert dict(report.counts) == {K.ADDRESS: 1, K.PHONE: 1}


@pytest.mark.parametrize(
    "cue",
    [
        "mera pata",
        "amar thikana",
        "en mukavari",
        "nanna vilasa",
        "ente vilasam",
        "maru sarname",
        "mero thegana",
    ],
)
def test_romanized_address_cues_with_english_numbers(cue: str) -> None:
    report = mask_with_report(f"send to {cue} 12 Lake Road, Testcity phone 9876543210")
    assert report.text.value == f"send to {cue} [ADDRESS] phone XXXXXX3210"
    assert dict(report.counts) == {K.ADDRESS: 1, K.PHONE: 1}


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("I am Ramesh, my meter is faulty", "I am [NAME_1], my meter is faulty"),
        ("I'm Sunita Devi from Jajpur", "I'm [NAME_1] from Jajpur"),
        ("Hello, this is Ramesh Patnaik speaking", "Hello, this is [NAME_1] speaking"),
        ("ମୋ ନାମ ସୁନିତା ଦେବୀ", "ମୋ ନାମ [NAME_1]"),
        ("ମୋର ନାମ ରମେଶ ଅଟେ", "ମୋର ନାମ [NAME_1] ଅଟେ"),
        ("mo naam Ramesh", "mo naam [NAME_1]"),
        ("amar naam Rabi Das", "amar naam [NAME_1]"),
        ("என் பெயர் ரமேஷ்", "என் பெயர் [NAME_1]"),
        ("నా పేరు రమేష్", "నా పేరు [NAME_1]"),
    ],
)
def test_more_self_introductions_mask_the_name(text: str, masked: str) -> None:
    assert mask(text).value == masked


@pytest.mark.parametrize(
    "text",
    [
        "I am facing a power cut since morning",
        "I am not getting my bill",
        "I am Unable to pay online",
        "This is urgent, the line is down",
        "This is My second complaint",
        "I'm very upset about the bill",
    ],
)
def test_ordinary_i_am_sentences_are_not_masked(text: str) -> None:
    assert mask(text).value == text


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("Vill: Rampur, PO Jajpur, PIN 755001", "Vill: [ADDRESS], PO [ADDRESS], PIN [ADDRESS]"),
        ("P.O. Kendrapara, Pin code 754211", "P.O. [ADDRESS], Pin code [ADDRESS]"),
        ("PIN: 751 001", "PIN: [ADDRESS]"),
    ],
)
def test_post_office_and_pin_without_a_colon_are_masked(text: str, masked: str) -> None:
    assert mask(text).value == masked


# One row per language in the address cue table (#719): the bare word, a possessive, a question
# about the address, and a place. A bare word with no separator is masked only when an address
# follows (a digit or a comma, and not a question); with a separator it is a form label.
ADDRESS_LANGUAGES: dict[str, tuple[str, str, str, str]] = {
    "en": ("address", "my address", "address change takes how long?", "Lake View Puri"),
    "hi": ("पता", "मेरा पता", "पता कैसे बदलें?", "गांधी नगर"),
    "bn": ("ঠিকানা", "আমার ঠিকানা", "ঠিকানা কীভাবে বদলাব?", "লেক রোড"),
    "ta": ("முகவரி", "எனது முகவரி", "முகவரி மாற்றுவது எப்படி?", "ஏரி சாலை"),
    "te": ("చిరునామా", "నా చిరునామా", "చిరునామా ఎలా మార్చాలి?", "సరస్సు రోడ్"),
    "kn": ("ವಿಳಾಸ", "ನನ್ನ ವಿಳಾಸ", "ವಿಳಾಸ ಬದಲಾಯಿಸುವುದು ಹೇಗೆ?", "ಕೆರೆ ರಸ್ತೆ"),
    "ml": ("വിലാസം", "എന്റെ വിലാസം", "വിലാസം എങ്ങനെ മാറ്റാം?", "തടാകം റോഡ്"),
    "pa": ("ਪਤਾ", "ਮੇਰਾ ਪਤਾ", "ਪਤਾ ਕਿਵੇਂ ਬਦਲਣਾ ਹੈ?", "ਗਾਂਧੀ ਨਗਰ"),
    "gu": ("સરનામું", "મારું સરનામું", "સરનામું કેવી રીતે બદલવું?", "ગાંધી નગર"),
    "or": ("ଠିକଣା", "ମୋ ଠିକଣା", "ଠିକଣା କିପରି ବଦଳାଇବି?", "ଗାନ୍ଧୀ ନଗର"),
    "as": ("ঠিকনা", "মোৰ ঠিকনা", "ঠিকনা কেনেকৈ সলনি কৰিম?", "গান্ধী নগৰ"),
    "mr": ("पत्ता", "माझा पत्ता", "पत्ता कसा बदलायचा?", "लेक रोड"),
    "ne": ("ठेगाना", "मेरो ठेगाना", "ठेगाना कसरी बदल्ने?", "गान्धी नगर"),
    "sa": ("आवास", "मम आवासः", "आवास परिवर्तनं कथम्?", "गान्धीनगरम्"),
    "sd": ("پتو", "منهنجو پتو", "پتو ڪيئن بدلجي؟", "گانڌي نگر"),
    "ur": ("پتہ", "میرا پتہ", "پتہ کیسے تبدیل کریں؟", "گاندھی نگر"),
    "brx": ("पता", "मेरा पता", "पता बदलनो?", "गान्धी नगर"),
    "doi": ("पता", "मेरा पता", "पता किस चाल्ली बदलना?", "गांधी नगर"),
    "ks": ("پتہ", "میر پتہ", "پتہ کِتھ کٕنۍ بدلاو؟", "گاندھی نگر"),
    "kok": ("पत्तो", "मांय पत्तो", "पत्तो कसो बदलचो?", "गांधी नगर"),
    "mai": ("पता", "हमार पता", "पता कोना बदलब?", "गांधी नगर"),
    "mni": ("ঠিকানা", "অইথিবা ঠিকানা", "ঠিকানা করম্না হোংদোকপগে?", "গান্ধী নগর"),
    "sat": ("ᱴᱷᱤᱠᱟᱱᱟ", "ᱤᱧᱟᱜ ᱴᱷᱤᱠᱟᱱᱟ", "ᱴᱷᱤᱠᱟᱱᱟ ᱪᱮᱫ ᱞᱮᱠᱟ ᱵᱚᱫᱚᱞ?", "ᱜᱟᱸᱫᱷᱤ ᱱᱚᱜᱚᱨ"),
}
# The romanised bare words in the table, each with a question about the address.
ROMANISED_BARE = (
    "thikana",
    "mukavari",
    "chirunama",
    "vilasa",
    "vilasam",
    "pata",
    "sarname",
    "patta",
    "thegana",
    "avasa",
    "patto",
)


def test_the_address_test_table_covers_every_language_and_cue() -> None:
    assert set(ADDRESS_LANGUAGES) == set(_ADDRESS_CUES)
    for lang, (bare, possessive, _question, _place) in ADDRESS_LANGUAGES.items():
        cues = _ADDRESS_CUES[lang]
        assert any(re.fullmatch(cue, bare, re.IGNORECASE) for cue in cues.bare), lang
        assert any(re.fullmatch(cue, possessive, re.IGNORECASE) for cue in cues.lead), lang
    romanised = {c for cues in _ADDRESS_CUES.values() for c in cues.bare if c.isascii()}
    assert romanised - {r"(?<!mail )(?<!ip )(?<!mac )address"} == set(ROMANISED_BARE)


@pytest.mark.parametrize("lang", sorted(ADDRESS_LANGUAGES))
def test_a_bare_address_word_in_a_question_is_kept(lang: str) -> None:
    question = ADDRESS_LANGUAGES[lang][2]
    assert mask(question).value == question


@pytest.mark.parametrize("lang", sorted(ADDRESS_LANGUAGES))
@pytest.mark.parametrize(
    "sep", [": ", " - ", "\u2014", " \u2013 ", "\uff1a", ":"]
)  # em/en dash, full-width colon
def test_a_bare_address_word_with_a_separator_masks_the_address(lang: str, sep: str) -> None:
    bare, _possessive, _question, place = ADDRESS_LANGUAGES[lang]
    report = mask_with_report(f"{bare}{sep}12 {place}, 751001")
    assert report.text.value == f"{bare}{sep}[ADDRESS]"
    assert dict(report.counts) == {K.ADDRESS: 1}


@pytest.mark.parametrize("lang", sorted(ADDRESS_LANGUAGES))
def test_a_bare_address_word_before_a_numbered_address_masks_it(lang: str) -> None:
    bare, _possessive, _question, place = ADDRESS_LANGUAGES[lang]
    report = mask_with_report(f"{bare} 12 {place}")
    assert report.text.value == f"{bare} [ADDRESS]"
    assert dict(report.counts) == {K.ADDRESS: 1}


@pytest.mark.parametrize("lang", sorted(ADDRESS_LANGUAGES))
def test_a_possessive_address_cue_masks_the_address(lang: str) -> None:
    _bare, possessive, _question, place = ADDRESS_LANGUAGES[lang]
    report = mask_with_report(f"{possessive} 12 {place}")
    assert report.text.value == f"{possessive} [ADDRESS]"
    assert dict(report.counts) == {K.ADDRESS: 1}


@pytest.mark.parametrize("word", ROMANISED_BARE)
def test_romanised_bare_address_words(word: str) -> None:
    assert mask(f"{word} kaise badle?").value == f"{word} kaise badle?"
    assert mask(f"{word}: 12 gandhi nagar").value == f"{word}: [ADDRESS]"
    assert mask(f"{word} 12 gandhi nagar").value == f"{word} [ADDRESS]"
    assert mask(f"{word} gandhi nagar, cuttack").value == f"{word} [ADDRESS]"


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("ঠিকানা ১২ লেক রোড, কলকাতা", "ঠিকানা [ADDRESS]"),
        ("ঠিকানা হল ১২ লেক রোড", "ঠিকানা [ADDRESS]"),
        ("முகவரி 12 ஏரி சாலை, சென்னை", "முகவரி [ADDRESS]"),
        ("ଠିକଣା ଗାଁ ବଡପଡା, କଟକ", "ଠିକଣା [ADDRESS]"),
        ("पत्ता 12 लेक रोड, पुणे", "पत्ता [ADDRESS]"),
        ("mukavari 12 eri salai chennai", "mukavari [ADDRESS]"),
        ("আমার বাড়ির ঠিকানা ১২ লেক রোড", "আমার বাড়ির ঠিকানা [ADDRESS]"),
        ("என் வீட்டு முகவரி 12 ஏரி சாலை", "என் வீட்டு முகவரி [ADDRESS]"),
        ("ঠিকানা—১২ লেক রোড", "ঠিকানা—[ADDRESS]"),
        ("ঠিকানা\uff1a১২ লেক রোড", "ঠিকানা\uff1a[ADDRESS]"),  # full-width colon
        ("ঠিকানা ১২ লেক রোড phone 9876543210", "ঠিকানা [ADDRESS] phone XXXXXX3210"),
    ],
)
def test_native_addresses_without_a_colon_are_masked(text: str, masked: str) -> None:
    """#719 review: the street, PIN and city rules are Latin-only, so for native script the
    address word is the only catch; it must not need a colon."""
    assert mask(text).value == masked


@pytest.mark.parametrize(
    "text",
    [
        "ঠিকানা কীভাবে বদলাব?",
        "ঠিকানা বদলাতে চাই",
        "पता नहीं, 2 दिन से बिजली नहीं है",
        "मुझे पता है, 2 बिल बाकी हैं",
        "pata nahi, 2 din se light nahi",
        "ਪਤਾ ਨਹੀਂ, 2 ਦਿਨ ਤੋਂ ਬਿਜਲੀ ਨਹੀਂ",
        "please address the 2 complaints",
        "IP address 192.168.0.1 is blocked",
    ],
)
def test_a_bare_address_word_that_is_not_an_address_is_kept(text: str) -> None:
    """ "पता"/"pata" also mean "know" and "address" is also a verb; a question stays a question."""
    assert mask(text).value == text
