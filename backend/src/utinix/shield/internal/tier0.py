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
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType

from utinix.contracts.text import MaskedText
from utinix.shield.internal.fold import fold
from utinix.shield.internal.labels import (
    aadhaar_labelled,
    consumer_labelled,
    mobile_layouts,
    pan_labelled,
)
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
# Groups may be split by up to two spaces, dots, dashes, slashes or underscores
# ("2345.6789.0124", "98765  43210", "2345/6789/0124"); the fold makes en dashes, middle dots,
# no-break spaces and zero-width characters read as one of these.
# A letter may touch the number on the left ("Aadhaar234567890124", "Mob9876543210"): labels
# are often typed without a space, and over-masking a code is safer than missing a number.
_SEP = r"[ ./_-]{0,2}"


def _overlapping(body: str) -> re.Pattern[str]:
    """Every candidate at every start, overlaps included, as group ``c``. A candidate that a
    later check rejects (a bad checksum) then never hides the identifier that starts inside it:
    ``Plot 4521 2345 6789 0124`` yields ``4521 2345 6789`` (rejected) and ``2345 6789 0124``.
    Each start costs one bounded match attempt, so the scan stays linear."""
    return re.compile(r"(?=(?P<c>" + body + r"))")


_AADHAAR = _overlapping(r"(?<![0-9+])[2-9](?:" + _SEP + r"[0-9]){11}" + _R)  # "+91" is a phone
_PHONE = _overlapping(r"(?<![0-9])(?:\+91[ -]?|91[ -]?|0)?[6-9](?:" + _SEP + r"[0-9]){9}" + _R)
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


@dataclass(frozen=True, slots=True)
class IdentifierSpan:
    """One identifier at ``[start, end)`` of the text given to ``identifier_spans``, its kind,
    and the mask that replaces it. The repr leaves out the mask, which keeps the last digits."""

    start: int
    end: int
    kind: IdentifierKind
    mask: str = field(repr=False)


type _Candidate = tuple[int, int, IdentifierKind]
K = IdentifierKind


def _aadhaar(work: str) -> Iterator[_Candidate]:
    for m in _AADHAAR.finditer(work):
        if verhoeff_valid(_only_digits(m["c"])):  # else the digit-run rule decides
            yield m.start("c"), m.end("c"), K.AADHAAR


def _phone(work: str) -> Iterator[_Candidate]:
    for m in _PHONE.finditer(work):
        yield m.start("c"), m.end("c"), K.PHONE


def _shape(pattern: re.Pattern[str], kind: IdentifierKind) -> Callable[[str], Iterator[_Candidate]]:
    def find(work: str) -> Iterator[_Candidate]:
        for m in pattern.finditer(work):
            yield m.start(), m.end(), kind

    return find


def _digit_runs(work: str) -> Iterator[_Candidate]:
    for m in _DIGIT_RUN.finditer(work):
        window = (max(0, m.start() - _BANK_CONTEXT), m.end() + _BANK_CONTEXT)
        if len(m[0]) > _LONGEST_ACCOUNT:
            kind = K.LONG_NUMBER
        elif _CONSUMER_WORDS.search(work, *window) or not _BANK_WORDS.search(work, *window):
            kind = K.CONSUMER_NUMBER  # WBSEDCL consumer IDs have 9 digits, others 10 to 12
        else:
            kind = K.BANK_ACCOUNT
        yield m.start(), m.end(), kind


# In priority order: where candidates overlap, the earliest rule names the kind.
_RULES: tuple[Callable[[str], Iterator[_Candidate]], ...] = (
    _aadhaar,
    _phone,
    _shape(_PAN, K.PAN),
    _shape(_IFSC, K.IFSC),
    _shape(_EPIC, K.VOTER_ID),
    _shape(_METER, K.METER_SERIAL),
    _digit_runs,
    aadhaar_labelled,  # a label makes a number personal whatever its check digit
    mobile_layouts,
    pan_labelled,
    consumer_labelled,
)
_PRIORITY = {K.AADHAAR: 0, K.PHONE: 1, K.PAN: 2, K.IFSC: 3, K.VOTER_ID: 4, K.METER_SERIAL: 5}


def _meter_mask(raw: str) -> str:
    m = _METER.fullmatch(raw)
    return f"{m['make'].upper()}-XXXX{m['digits'][-_KEEP:]}" if m else _keep_last(raw)


# The mask of a span that is exactly one match of a shaped rule, as the PII pack shows it.
_SHAPE_MASKS: dict[IdentifierKind, Callable[[str], str]] = {
    K.PAN: lambda raw: "XXXXX" + _only_digits(raw) + "X",
    K.IFSC: lambda raw: raw[:5].upper() + "XXXXXX",
    K.VOTER_ID: _keep_last,
    K.METER_SERIAL: _meter_mask,
}


def _render(kind: IdentifierKind, raw: str, single: bool) -> str:
    """The mask for ``raw`` (folded text). A shape keeps its own form only when the span is that
    one match; a merged span keeps at most its last four digits."""
    digits = _only_digits(raw)
    if kind is K.AADHAAR:
        return "XXXX XXXX " + digits[-_KEEP:]
    if kind is K.PHONE:
        return "XXXXXX" + digits[-_KEEP:]
    if single and kind in _SHAPE_MASKS:
        return _SHAPE_MASKS[kind](raw)
    return _keep_last(digits) if len(digits) > _KEEP else "X" * len(raw)


def identifier_spans(text: str, view: PiiView = PROMPT) -> tuple[IdentifierSpan, ...]:
    """The Tier-0 identifiers in ``text`` that ``view`` masks: sorted, disjoint, with offsets
    into ``text`` itself. Rules match on a same-length fold (``fold.fold``), every candidate is
    found, overlaps included, and overlapping candidates merge into one span. One pass per rule
    and one sort: linear in the text, however many identifiers it holds."""
    work = fold(text)
    found = sorted(
        (start, _PRIORITY.get(kind, len(_PRIORITY)), end, kind)
        for rule in _RULES
        for start, end, kind in rule(work)
        if not view.keeps(kind, work[start:end])
    )
    merged: list[tuple[int, int, int, IdentifierKind, bool]] = []  # start, end, rank, kind, single
    for start, rank, end, kind in found:
        if merged and (start, end) == merged[-1][:2]:  # the same span found twice: one identifier
            continue
        if merged and start < merged[-1][1]:  # overlaps: merge; the higher-priority kind wins
            first, last_end, last_rank, last_kind, _ = merged[-1]
            best = (last_rank, last_kind) if last_rank <= rank else (rank, kind)
            merged[-1] = (first, max(end, last_end), *best, False)
        else:
            merged.append((start, end, rank, kind, True))
    return tuple(
        IdentifierSpan(start, end, kind, _render(kind, work[start:end], single))
        for start, end, _, kind, single in merged
    )


def redact(text: str, spans: Sequence[IdentifierSpan], offset: int = 0) -> str:
    """``text`` with each span replaced by its mask; span offsets count from ``offset``, so a
    slice of the scanned text can be redacted with the spans that fall inside it."""
    out: list[str] = []
    cursor = 0
    for span in spans:
        out += (text[cursor : span.start - offset], span.mask)
        cursor = span.end - offset
    out.append(text[cursor:])
    return "".join(out)


def mask_text(
    text: str,
    view: PiiView = PROMPT,
    own_name: str | None = None,
    names: dict[str, int] | None = None,
) -> MaskReport:
    """Mask every identifier in ``text`` that ``view`` (prompt, answer or log, from the Personal
    data policy) does not keep, and count them by kind.

    ``own_name`` is the signed-in caller's own name from the verified session (I-2); a
    self-introduction cue leaves that exact name as typed instead of masking it (#CH-33). It is
    off by default, so every other caller and every document still masks every name.

    ``names``, when given, is filled with this call's numbered names, so the entity detector
    can share their numbers; the caller's local, never stored or logged (I-1, I-6).
    """
    counts: Counter[IdentifierKind] = Counter()
    blocked: set[IdentifierKind] = set()

    def hit(kind: IdentifierKind, masked: str, original: str) -> str:
        if view.keeps(kind, original):
            return original
        count(kind)
        return masked

    def count(kind: IdentifierKind) -> None:
        counts[kind] += 1
        if view.action(kind) is PiiAction.BLOCK:
            blocked.add(kind)

    masked = _normalise(text)
    masked = mask_email(masked, hit)  # first, so digits in an address are not a phone
    spans = identifier_spans(masked, view)
    for span in spans:
        count(span.kind)
    masked = redact(masked, spans)
    masked = mask_names_and_addresses(masked, hit, own_name, names)
    kinds = tuple(sorted(blocked))
    return MaskReport(MaskedText(masked), MappingProxyType(dict(counts)), blocked=kinds)
