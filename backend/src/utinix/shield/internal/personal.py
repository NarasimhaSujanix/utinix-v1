"""Names, email addresses and postal addresses in user text (CH-33, I-1).

Rules with cues, no model: an email has a fixed shape; a name is masked after a cue such as
"my name is" (in English, romanised and 11 Indian scripts), "I am Ramesh", "Shri" or "S/o"; an
address after "my address is" (22 scheduled languages), a form label such as "Vill:" or "P.O.",
a PIN code, a street ("12 Lake Road"), or "Kolkata - 700001". Names with no cue need a model
(Presidio, behind ``EntityDetector``). Masks keep nothing of the value. Names are numbered in
order of first appearance within one text (``[NAME_1]``, ``[NAME_2]``, #260), and a titled
public figure named for a holiday is kept (#152, ``public_names``).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

from utinix.shield.internal.public_names import is_public_occasion, normalise_name
from utinix.shield.ports import IdentifierKind

Hit = Callable[[IdentifierKind, str, str], str]  # kind, mask, original
NAME_MASK = "[NAME]"  # what ``hit`` is asked for; the text gets a numbered ``name_token``
NAME_TOKEN = re.compile(r"\[NAME_(\d+)\]")

EMAIL = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![\w-])"
)

# Words that end a name or show that the "name" is something else ("my name is wrong").
_STOP = (
    "is|am|are|was|and|or|but|from|here|my|me|i|the|a|an|of|on|in|to|for|with|please|pls|sir|"
    "madam|ji|hai|hain|hoon|hun|hu|h|aur|ka|ki|ke|se|mein|bol|raha|rahi|speaking|calling|not|"
    "wrong|incorrect|misspelled|spelled|spelling|changed|change|update|updated|correction|"
    "galat|nahi|nahin|badalna|badalwana|badla|missing|on|in|bill|meter|connection"
)
_WORD = rf"(?!(?:{_STOP})\b)[^\s,.;:!?।()\[\]\"'0-9]+"
_NAME_ANY_CASE = re.compile(
    r"(?i:\b(?:my name is|my name:|name\s*[:\-]|mera naam|myself"
    # romanised "my name is" in Odia, Bengali, Tamil, Telugu, Kannada, Malayalam, Gujarati, Marathi
    r"|mo naam|mora naa|mora naam|amar naam|en peyar|naa peru|nanna hesaru|ente peru|maru naam"
    r"|majhe naav|maza nav)\s+)"
    rf"(?P<name>(?i:{_WORD})(?:[ ]+(?i:{_WORD})){{0,2}})"
)
_CAP = r"(?:[A-Z][a-z'\-]+|[A-Z]\.?)"
# The word after a titled name that names an occasion, not the person ("Dr B R Ambedkar
# Jayanti", "Shri Jagannath Rath Yatra"): it stays, so a holiday question keeps its subject.
_OCCASION = r"(?:Jayanti|Jayanthi|Diwas|Divas|Day|Puja|Utsav|Mela|Yatra|Sankranti|Parba|Smriti)\b"
# Only a word after the first can be an occasion: "Smt Jayanti" is a person, and is masked.
_TITLED_CAP = rf"(?!{_OCCASION}){_CAP}"
_NAME_TITLED = re.compile(
    r"(?i:\b(?:mr|mrs|ms|dr|smt|shri|sri|kumari|[sdwc]/o)\.?\s+)"
    rf"(?P<name>{_CAP}(?:\s*{_TITLED_CAP}){{0,3}})(?![a-z])"
)
# "My name is" in Hindi, Bengali, Odia, Tamil, Telugu, Kannada, Malayalam, Gujarati, Punjabi,
# Marathi and Assamese; the stops are "is", "am" and "and" in those languages.
_INDIC_STOP = r"है|हूँ|हूं|এবং|আর|ଅଟେ|ଅଟନ୍ତି|ଏବଂ|ஆகும்|மற்றும்|అని|మరియు|ಮತ್ತು|ആണ്|છે|ਹੈ|आहे|হয়"
_NAME_INDIC = re.compile(
    r"(?:मेरा नाम|नाम\s*[:\-]|আমার নাম|নাম\s*[:\-]|ମୋ ନାମ|ମୋର ନାମ|என் பெயர்|எனது பெயர்"
    r"|నా పేరు|ನನ್ನ ಹೆಸರು|എന്റെ പേര്|મારું નામ|ਮੇਰਾ ਨਾਮ|माझे नाव|माझं नाव|মোৰ নাম)\s*"
    rf"(?P<name>(?:(?!{_INDIC_STOP})[^\s,।!?0-9]+)(?:\s+(?!{_INDIC_STOP})[^\s,।!?0-9]+){{0,2}})"
)
# "I am Ramesh", "this is Ramesh Patnaik": a self-introduction only when the name is capitalised,
# so "I am facing a power cut" is left alone; these words are never a name here.
_INTRO_STOP = (
    _STOP + "|unable|facing|getting|having|very|really|so|too|urgent|sorry|happy|upset|angry|"
    "writing|your|our|their|his|her|it|this|that|regarding|about|second|first|third|again|"
    "still|also|just|new|old|senior|junior|consumer|customer|staff|employee|working|not|no"
)
_INTRO_WORD = rf"(?!(?i:{_INTRO_STOP})\b){_CAP}"
_NAME_INTRO = re.compile(
    r"(?i:\b(?:i am|i'm|this is)\s+)"
    rf"(?P<name>{_INTRO_WORD}(?:[ ]+{_INTRO_WORD}){{0,2}})(?![A-Za-z'])"
)
_ADDRESS_CUES: Mapping[str, tuple[str, ...]] = {
    "en": ("my address(?: is)?", r"(?<!mail )address\s*(?:is|[:\-])"),
    "hi": ("मेरा पता", r"पता\s*[:\-]", "mera pata", "mera address"),
    "bn": ("আমার ঠিকানা", r"ঠিকানা\s*[:\-]?", "amar thikana", r"thikana\s*[:\-]"),
    "ta": (
        "எனது முகவரி",
        r"முகவரி\s*[:\-]?",
        "en mukavari",
        "en mugavari",
        r"mukavari\s*[:\-]?",
    ),
    "te": ("నా చిరునామా", r"చిరునామా\s*[:\-]?", "na chirunama", r"chirunama\s*[:\-]?"),
    "kn": ("ನನ್ನ ವಿಳಾಸ", r"ವಿಳಾಸ\s*[:\-]?", "nanna vilasa", r"vilasa\s*[:\-]?"),
    "ml": ("എന്റെ വിലാസം", r"വിലാസം\s*[:\-]?", "ente vilasam", r"vilasam\s*[:\-]?"),
    "pa": ("ਮੇਰਾ ਪਤਾ", r"ਪਤਾ\s*[:\-]?", "mera pata", r"pata\s*[:\-]"),
    "gu": ("મારું સરનામું", r"સરનામું\s*[:\-]?", "maru sarname", r"sarname\s*[:\-]?"),
    "or": ("ମୋ ଠିକଣା", r"ଠିକଣା\s*[:\-]?", "mo thikana", r"thikana\s*[:\-]"),
    "as": ("মোৰ ঠিকনা", r"ঠিকনা\s*[:\-]?", "mor thikana", r"thikana\s*[:\-]"),
    "mr": ("माझा पत्ता", r"पत्ता\s*[:\-]?", "maja patta", r"patta\s*[:\-]?"),
    "ne": ("मेरो ठेगाना", r"ठेगाना\s*[:\-]?", "mero thegana", r"thegana\s*[:\-]?"),
    "sa": ("मम आवासः", r"आवास\s*[:\-]?", "mama avasah", r"avasa\s*[:\-]?"),
    "sd": ("منهنجو پتو", r"پتو\s*[:\-]?", "manhjo pata", r"pata\s*[:\-]"),
    "ur": ("میرا پتہ", r"پتہ\s*[:\-]?", "mera pata", r"pata\s*[:\-]"),
    "brx": ("मेरा पता", r"पता\s*[:\-]", "mera pata"),
    "doi": ("मेरा पता", r"पता\s*[:\-]", "mera pata"),
    "ks": ("میر پتہ", r"پتہ\s*[:\-]?", "mera pata"),
    "kok": ("मांय पत्तो", r"पत्तो\s*[:\-]?", "maiy patto", r"patto\s*[:\-]?"),
    "mai": ("हमार पता", r"पता\s*[:\-]", "hamar pata"),
    "mni": ("অইথিবা ঠিকানা", r"ঠিকানা\s*[:\-]?", "eithiba thikana", r"thikana\s*[:\-]"),
    "sat": ("ᱤᱧᱟᱜ ᱴᱷᱤᱠᱟᱱᱟ", r"ᱴᱷᱤᱠᱟᱱᱟ\s*[:\-]?", "ijag thikana", r"thikana\s*[:\-]"),
}
_ADDRESS_CUE = re.compile(
    r"(?i:\b(?:" + "|".join(cue for cues in _ADDRESS_CUES.values() for cue in cues) + r")\s*)"
    r"(?!\[)(?P<address>[^\n।]{4,150}?)"
    r"(?=\n|।|$|\.\s+[A-Z]|\s+(?i:and my|aur mera|phone|mobile|bank|account|a/c|acct|"
    r"consumer|customer)\b)"
)
_ADDRESS_FIELD = re.compile(
    r"(?i:\b(?:vill(?:age)?|p\.?\s?o|p\.?\s?s|dist(?:rict)?|pin\s?(?:code)?|"
    r"गाँव|ग्राम|ডাকঘর|জেলা|ஊர்|கிராமம்|மாவட்டம்|గ్రామం|జిల్లా|ಗ್ರಾಮ|ಜಿಲ್ಲೆ|"
    r"ഗ്രാമം|ജില്ല|ਪਿੰਡ|ਜ਼ਿਲ੍ਹਾ|ગામ|જિલ્લો|ଗ୍ରାମ|ଜିଲ୍ଲା|गाव|जिल्हा|"
    r"गाउँ|जिल्ला|گاؤں|ضلع)\.?\s*[:\-]\s*)"
    r"(?!\[)(?P<address>[^,\n;।]{1,60})"
)
# "PO Jajpur", "P.O. Kendrapara" and "PIN 755001" without the colon _ADDRESS_FIELD needs.
_POST_OFFICE = re.compile(
    r"\b(?:P\.?\s?O\.?|(?i:post office))\s+(?P<address>[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\b"
)
_PIN = re.compile(r"\b(?i:pin(?:\s?code)?)\s*[:\-]?\s*(?P<address>[1-9][0-9]{2}\s?[0-9]{3})\b")
_STREET = re.compile(
    r"\b\d{1,5}[A-Za-z]?(?:/\d{1,5}[A-Za-z]?)*,?\s+(?:[A-Z][a-z]+\s+){1,3}"
    r"(?:Road|Rd|Lane|Ln|Street|St|Sarani|Para|Pally|Palli|Nagar|Colony|Bazar|Bazaar|Avenue|Ave"
    r"|Marg|Path)\b\.?"
)
_CITY_PIN = re.compile(
    r"\b(?!(?:Total|Amount|Bill|Due|Paid|Balance|Units|Rs|Arrear|Arrears)\b)[A-Z][a-z]+"
    r"\s*-\s*[1-9][0-9]{5}\b"
)


def mask_email(text: str, hit: Hit) -> str:
    return EMAIL.sub(lambda m: hit(IdentifierKind.EMAIL, "[EMAIL]", m[0]), text)


def own_name_tokens(own_name: str | None) -> frozenset[str]:
    """The signed-in caller's own name, normalised for the self-introduction exception (#CH-33).

    Returns the casefolded full name and its first token (both at least two characters), so a
    caller may be spared masking when they introduce themselves by either. Empty when there is
    no name, which turns the exception off and the masker masks every name, as before. The name
    comes from the verified Keystone session (I-2); it is never read from the message.
    """
    if not own_name:
        return frozenset()
    parts = [p for p in own_name.casefold().split() if len(p) >= 2]
    if not parts:
        return frozenset()
    return frozenset({" ".join(parts), parts[0]})


def name_token(number: int) -> str:
    """The mask for the ``number``-th distinct name in one text: ``[NAME_1]``, ``[NAME_2]``."""
    return f"[NAME_{number}]"


def mask_names_and_addresses(
    text: str, hit: Hit, own_name: str | None = None, numbers: dict[str, int] | None = None
) -> str:
    # Distinct names numbered in order of first appearance, for this call only (#260): the dict
    # dies with the call, so there is no key, no hash and nothing kept between texts (ADR 0007).
    # ``Shield.mask_message`` passes its own ``numbers`` for the detector; that call's local.
    # Numbers carry on after any ``[NAME_n]`` already in the text: the answer path masks model
    # output that echoes the prompt's tokens, and two people must never share one.
    numbers = {} if numbers is None else numbers
    first = max((int(n) for n in NAME_TOKEN.findall(text)), default=0) + 1

    def masked_name(original: str) -> str:
        value = hit(IdentifierKind.NAME, NAME_MASK, original)
        if value != NAME_MASK:  # the view keeps names (a document)
            return value
        return name_token(numbers.setdefault(normalise_name(original), first + len(numbers)))

    def group(name: str, mask: Callable[[str], str]) -> Callable[[re.Match[str]], str]:
        def sub(m: re.Match[str]) -> str:
            start, end = m.span(name)
            value = mask(m[name])
            return m[0][: start - m.start()] + value + m[0][end - m.start() :]

        return sub

    name = group("name", masked_name)
    own = own_name_tokens(own_name)

    def titled_name(m: re.Match[str]) -> str:
        # A titled name is a third party and masked, unless it is a listed public figure named
        # for an occasion ("Dr B R Ambedkar Jayanti", #152).
        return m[0] if is_public_occasion(m["name"], m.string[m.end() :]) else name(m)

    def self_name(m: re.Match[str]) -> str:
        # The caller's own name, after a self-introduction cue, is left as typed (#CH-33): only
        # the exact verified name (I-2), matched whole or by first token. This masks nothing less
        # and reverses nothing, so I-6 holds; a different name here is still masked.
        if own and " ".join(m["name"].casefold().split()) in own:
            return m[0]
        return name(m)

    address = group("address", lambda v: hit(IdentifierKind.ADDRESS, "[ADDRESS]", v))
    for pattern in (_NAME_ANY_CASE, _NAME_INDIC, _NAME_INTRO):  # self-introduction
        text = pattern.sub(self_name, text)
    text = _NAME_TITLED.sub(titled_name, text)
    text = _ADDRESS_CUE.sub(address, text)
    text = _ADDRESS_FIELD.sub(address, text)
    text = _POST_OFFICE.sub(address, text)
    text = _PIN.sub(address, text)
    text = _STREET.sub(lambda m: hit(IdentifierKind.ADDRESS, "[ADDRESS]", m[0]), text)
    return _CITY_PIN.sub(lambda m: hit(IdentifierKind.ADDRESS, "[ADDRESS]", m[0]), text)
