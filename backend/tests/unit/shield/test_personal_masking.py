"""Names, emails and addresses are masked in user text after a cue (CH-33, I-1); answers keep
the ones that come from documents."""

from __future__ import annotations

import pytest

from utinix.shield.api import Shield, ShieldPorts, mask, mask_with_report
from utinix.shield.fakes import FakeClock, FakeDecisionSink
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
