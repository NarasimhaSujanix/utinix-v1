"""Tier-0 masking: patterns and checksums for Indian identifiers, no models (CH-33, I-6).

Each match becomes a mask that keeps at most the last four characters, as the India PII pack
shows them (AD-SF-04), e.g. ``XXXX XXXX 2346``. Nothing is kept that could unmask it. The rules
over-mask rather than miss: every run of 9 or more digits is masked, as a consumer number
unless a bank word is near and no consumer word is.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping
from types import MappingProxyType

from utinix.contracts.text import MaskedText
from utinix.shield.internal.personal import mask_email, mask_names_and_addresses
from utinix.shield.internal.pii_policy import PROMPT, PiiAction, PiiView
from utinix.shield.ports import IdentifierKind, MaskReport

_KEEP = 4
_BANK_CONTEXT = 40  # characters each side of a 9- or 10-digit run searched for a bank word
_LONGEST_ACCOUNT = 18
# Invisible characters that could split a number; ZWJ/ZWNJ stay because Indic text needs them.
_INVISIBLE: dict[int, None] = {ord(c): None for c in "\u00ad\u200b\u2060\ufeff"}
# Unicode tag characters carry invisible ASCII ("ASCII smuggling"). They are revealed, so the
# masker sees any identifier inside and later rails see any instruction; nothing stays hidden.
HIDDEN_MARK = "[hidden text: "
_TAGS = re.compile("[" + chr(0xE0000) + "-" + chr(0xE007F) + "]+")

# Verhoeff tables (dihedral group D5): UIDAI's check digit for Aadhaar.
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)

_L = r"(?<![0-9A-Za-z])"
_R = r"(?![0-9A-Za-z])"
# Groups may be split by up to two spaces, dots or dashes ("2345.6789.0124", "98765  43210").
# A letter may touch the number on the left ("Aadhaar234567890124", "Mob9876543210"): labels
# are often typed without a space, and over-masking a code is safer than missing a number.
_SEP = r"[ .-]{0,2}"
_AADHAAR = re.compile(r"(?<![0-9+])[2-9](?:" + _SEP + r"[0-9]){11}" + _R)  # "+91 ..." is a phone
_PHONE = re.compile(r"(?<![0-9])(?:\+91[ -]?|91[ -]?|0)?[6-9](?:" + _SEP + r"[0-9]){9}" + _R)
_PAN = re.compile(_L + r"[A-Za-z]{3}[ABCFGHJLPTabcfghjlpt][A-Za-z][0-9]{4}[A-Za-z]" + _R)
_IFSC = re.compile(_L + r"[A-Za-z]{4}0[A-Za-z0-9]{6}" + _R)
_EPIC = re.compile(_L + r"[A-Za-z]{3}[0-9]{7}" + _R)
_METER = re.compile(_L + r"(?P<make>[A-Za-z]{2,5})-?(?P<digits>[0-9]{8})" + _R)
_DIGIT_RUN = re.compile(_L + r"[0-9]{9,}" + _R)
_BANK_CUES: Mapping[str, tuple[str, ...]] = {
    "en": ("bank", "account", "a/c", "acct"),
    "hi": ("खाता", "बैंक", "khatta", "khata"),
    "bn": ("ব্যাংক", "হিসাব", "byank", "hisab"),
    "ta": ("வங்கி", "கணக்கு", "vangi", "kanakku"),
    "te": ("బ్యాంకు", "ఖాతా", "byanku", "khata"),
    "kn": ("ಬ್ಯಾಂಕ್", "ಖಾತೆ", "byanka", "khate"),
    "ml": ("ബാങ്ക്", "അക്കൗണ്ട്", "banku", "akkount"),
    "pa": ("ਬੈਂਕ", "ਖਾਤਾ", "khata"),
    "gu": ("બેંક", "ખાતું", "khatu"),
    "or": ("ବ୍ୟାଙ୍କ", "ଖାତା", "byank", "khata"),
    "as": ("বেংক", "হিচাপ", "hisap"),
    "mr": ("बँक", "खाते", "khathe"),
    "ne": ("बैंक", "खाता", "khata"),
    "sa": ("बैंक", "खाता", "khata"),
    "sd": ("بينڪ", "اڪائونٽ", "hisab"),
    "ur": ("بینک", "اکاؤنٹ", "hisab"),
    "brx": ("बैंक", "खाता", "khata"),
    "doi": ("बैंक", "खाता", "khata"),
    "ks": ("بینک", "حساب", "hisab"),
    "kok": ("बॅंक", "खातें", "khatem"),
    "mai": ("बैंक", "खाता", "khata"),
    "mni": ("ব্যাংক", "হিসাব", "hisab"),
    "sat": ("ᱵᱮᱝᱠ", "ᱟᱠᱟᱣᱩᱱᱴ", "akount"),
}
_CONSUMER_CUES: Mapping[str, tuple[str, ...]] = {
    "en": (r"consumer", "customer", r"cons\.? ?no", r"\bcid\b"),
    "hi": ("उपभोक्ता", "ग्राहक", "upbhokta", "grahak"),
    "bn": ("গ্রাহক", "কনজিউমার", "grahok", "konsiumar"),
    "ta": ("நுகர்வோர்", "வாடிக்கையாளர்", "nugarvor", "vadikkaiyar"),
    "te": ("వినియోగదారులు", "కస్టమర్", "viniyogadarulu", "kastamar"),
    "kn": ("ಗ್ರಾಹಕ", "ಬಳಕೆದಾರ", "grahaka", "balakedara"),
    "ml": ("ഉപഭോക്താവ്", "കസ്റ്റമർ", "upabhoktavu", "kastamar"),
    "pa": ("ਗ੍ਰਾਹਕ", "ਉਪਭੋਗਤਾ", "grahak", "upbhogta"),
    "gu": ("ગ્રાહક", "ઉપભોક્તા", "grahak", "upbhokta"),
    "or": ("ଗ୍ରାହକ", "ଉପଭୋକ୍ତା", "grahak", "upbhokta"),
    "as": ("গ্ৰাহক", "ভোক্তা", "grahok", "bhokta"),
    "mr": ("ग्राहक", "उपभोक्ता", "grahak", "upbhokta"),
    "ne": ("उपभोक्ता", "ग्राहक", "upbhokta", "grahak"),
    "sa": ("उपभोक्ता", "ग्राहक", "upbhokta", "grahak"),
    "sd": ("صارف", "کسٹمر", "saraf", "kastamar"),
    "ur": ("صارف", "کسٹمر", "saraf", "kastamar"),
    "brx": ("उपभोक्ता", "ग्राहक", "upbhokta", "grahak"),
    "doi": ("उपभोक्ता", "ग्राहक", "upbhokta", "grahak"),
    "ks": ("صارف", "کسٹمر", "saraf", "kastamar"),
    "kok": ("उपभोक्ता", "ग्राहक", "upbhokta", "grahak"),
    "mai": ("उपभोक्ता", "ग्राहक", "upbhokta", "grahak"),
    "mni": ("ভোক্তা", "গ্রাহক", "bhokta", "grahok"),
    "sat": ("ᱩᱯᱵᱷᱳᱜᱤᱭᱟᱹ", "ᱜᱨᱟᱦᱚᱠ", "upbhogiya", "grahok"),
}
_BANK_WORDS = re.compile(
    "|".join(cue for cues in _BANK_CUES.values() for cue in cues), re.IGNORECASE
)
# A consumer word wins over a bank word ("consumer account no" is a consumer number).
_CONSUMER_WORDS = re.compile(
    "|".join(cue for cues in _CONSUMER_CUES.values() for cue in cues), re.IGNORECASE
)

Rule = Callable[[re.Match[str], str], str]


def verhoeff_valid(digits: str) -> bool:
    """True when the last digit is the Verhoeff check digit of the digits before it."""
    check = 0
    for i, ch in enumerate(reversed(digits)):
        check = _D[check][_P[i % 8][int(ch)]]
    return check == 0


def _normalise(text: str) -> str:
    """Reveal tag text; drop invisible splitters; map Devanagari, Bengali and other digits."""
    text = _TAGS.sub(_reveal, text).translate(_INVISIBLE)
    return "".join(
        str(unicodedata.digit(c)) if c.isdecimal() and not c.isascii() else c for c in text
    )


def _reveal(m: re.Match[str]) -> str:
    hidden = "".join(chr(ord(c) - 0xE0000) for c in m[0] if 0xE0020 <= ord(c) <= 0xE007E)
    return f"{HIDDEN_MARK}{hidden}]" if hidden else ""


def _keep_last(digits: str) -> str:
    return "X" * (len(digits) - _KEEP) + digits[-_KEEP:]


def _only_digits(raw: str) -> str:
    return "".join(c for c in raw if c.isdigit())


def mask_text(text: str, view: PiiView = PROMPT, own_name: str | None = None) -> MaskReport:
    """Mask every identifier in ``text`` that ``view`` (prompt, answer or log, from the Personal
    data policy) does not keep, and count them by kind.

    ``own_name`` is the signed-in caller's own name from the verified session (I-2); a
    self-introduction cue leaves that exact name as typed instead of masking it (#CH-33). It is
    off by default, so every other caller and every document still masks every name.
    """
    counts: Counter[IdentifierKind] = Counter()
    blocked: set[IdentifierKind] = set()

    def hit(kind: IdentifierKind, masked: str, original: str) -> str:
        if view.keeps(kind, original):
            return original
        counts[kind] += 1
        if view.action(kind) is PiiAction.BLOCK:
            blocked.add(kind)
        return masked

    def aadhaar(m: re.Match[str], _: str) -> str:
        digits = _only_digits(m[0])
        if not verhoeff_valid(digits):
            return m[0]  # not an Aadhaar; the digit-run rule still masks it if contiguous
        return hit(IdentifierKind.AADHAAR, "XXXX XXXX " + digits[-_KEEP:], m[0])

    def phone(m: re.Match[str], _: str) -> str:
        return hit(IdentifierKind.PHONE, "XXXXXX" + _only_digits(m[0])[-_KEEP:], m[0])

    def pan(m: re.Match[str], _: str) -> str:
        return hit(IdentifierKind.PAN, "XXXXX" + m[0][5:9] + "X", m[0])

    def ifsc(m: re.Match[str], _: str) -> str:
        return hit(IdentifierKind.IFSC, m[0][:5].upper() + "XXXXXX", m[0])

    def epic(m: re.Match[str], _: str) -> str:
        return hit(IdentifierKind.VOTER_ID, _keep_last(m[0]), m[0])

    def meter(m: re.Match[str], _: str) -> str:
        masked = f"{m['make'].upper()}-XXXX{m['digits'][-_KEEP:]}"
        return hit(IdentifierKind.METER_SERIAL, masked, m[0])

    def digit_run(m: re.Match[str], current: str) -> str:
        digits = m[0]
        window = (max(0, m.start() - _BANK_CONTEXT), m.end() + _BANK_CONTEXT)
        if len(digits) > _LONGEST_ACCOUNT:
            return hit(IdentifierKind.LONG_NUMBER, _keep_last(digits), digits)
        near_consumer = _CONSUMER_WORDS.search(current, *window) is not None
        if near_consumer or not _BANK_WORDS.search(current, *window):
            # WBSEDCL consumer IDs have 9 digits, other DISCOMs 10 to 12 (phones are masked first)
            return hit(IdentifierKind.CONSUMER_NUMBER, _keep_last(digits), digits)
        return hit(IdentifierKind.BANK_ACCOUNT, _keep_last(digits), digits)

    rules: tuple[tuple[re.Pattern[str], Rule], ...] = (
        (_AADHAAR, aadhaar),
        (_PHONE, phone),
        (_PAN, pan),
        (_IFSC, ifsc),
        (_EPIC, epic),
        (_METER, meter),
        (_DIGIT_RUN, digit_run),
    )
    masked = _normalise(text)
    masked = mask_email(masked, hit)  # first, so digits in an address are not a phone
    for pattern, rule in rules:
        masked = _apply(pattern, rule, masked)
    masked = mask_names_and_addresses(masked, hit, own_name)
    kinds = tuple(sorted(blocked))
    return MaskReport(MaskedText(masked), MappingProxyType(dict(counts)), blocked=kinds)


def _apply(pattern: re.Pattern[str], rule: Rule, text: str) -> str:
    return pattern.sub(lambda m: rule(m, text), text)
