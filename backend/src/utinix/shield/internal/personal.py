"""Names, email addresses and postal addresses in user text (CH-33, I-1).

Rules with cues, no model: an email has a fixed shape; a name is masked after a cue such as
"my name is", "mera naam", "Shri" or "S/o"; an address after "my address is", a form label such
as "Vill:" or "P.O.:", as a street ("12 Lake Road"), or as "Kolkata - 700001". Names with no cue
need a model (Presidio, behind ``EntityDetector``). Masks keep nothing of the value.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections.abc import Callable

from utinix.shield.ports import IdentifierKind

Hit = Callable[[IdentifierKind, str, str], str]  # kind, mask, original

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
    r"(?i:\b(?:my name is|my name:|name\s*[:\-]|mera naam|myself)\s+)"
    rf"(?P<name>(?i:{_WORD})(?:[ ]+(?i:{_WORD})){{0,2}})"
)
_CAP = r"(?:[A-Z][a-z'\-]+|[A-Z]\.?)"
_NAME_TITLED = re.compile(
    r"(?i:\b(?:mr|mrs|ms|dr|smt|shri|sri|kumari|[sdwc]/o)\.?\s+)"
    rf"(?P<name>{_CAP}(?:\s*{_CAP}){{0,3}})(?![a-z])"
)
_NAME_INDIC = re.compile(
    r"(?:मेरा नाम|नाम\s*[:\-]|আমার নাম|নাম\s*[:\-])\s*"
    r"(?P<name>(?:(?!है|हूँ|हूं|এবং|আর)[^\s,।!?0-9]+)(?:\s+(?!है|हूँ|हूं|এবং|আর)[^\s,।!?0-9]+){0,2})"
)
_ADDRESS_CUE = re.compile(
    r"(?i:\b(?:my address(?: is)?|(?<!mail )address\s*(?:is|[:\-]))\s*"
    r"|(?:मेरा पता|पता\s*:|ঠিকানা\s*[:\-]?)\s*)"
    r"(?!\[)(?P<address>[^\n।]{4,150}?)"
    r"(?=\n|।|$|\.\s+[A-Z]|\s+(?i:and my|aur mera|phone|mobile|consumer|customer)\b)"
)
_ADDRESS_FIELD = re.compile(
    r"(?i:\b(?:vill(?:age)?|p\.?\s?o|p\.?\s?s|dist(?:rict)?|pin\s?(?:code)?)\.?\s*[:\-]\s*)"
    r"(?!\[)(?P<address>[^,\n;।]{1,60})"
)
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


def mask_names_and_addresses(text: str, hit: Hit, own_name: str | None = None) -> str:
    def group(name: str, kind: IdentifierKind, mask: str) -> Callable[[re.Match[str]], str]:
        def sub(m: re.Match[str]) -> str:
            start, end = m.span(name)
            value = hit(kind, mask, m[name])
            return m[0][: start - m.start()] + value + m[0][end - m.start() :]

        return sub

    name = group("name", IdentifierKind.NAME, "[NAME]")
    own = own_name_tokens(own_name)

    def self_name(m: re.Match[str]) -> str:
        # The caller's own name, after a self-introduction cue, is left as typed (#CH-33): only
        # the exact verified name (I-2), matched whole or by first token. This masks nothing less
        # and reverses nothing, so I-6 holds; a different name here is still masked.
        if own and " ".join(m["name"].casefold().split()) in own:
            return m[0]
        return name(m)

    address = group("address", IdentifierKind.ADDRESS, "[ADDRESS]")
    for pattern in (_NAME_ANY_CASE, _NAME_INDIC):  # self-introduction: the caller's own name
        text = pattern.sub(self_name, text)
    text = _NAME_TITLED.sub(name, text)  # a titled name is a third party; always masked
    text = _ADDRESS_CUE.sub(address, text)
    text = _ADDRESS_FIELD.sub(address, text)
    text = _STREET.sub(lambda m: hit(IdentifierKind.ADDRESS, "[ADDRESS]", m[0]), text)
    return _CITY_PIN.sub(lambda m: hit(IdentifierKind.ADDRESS, "[ADDRESS]", m[0]), text)
