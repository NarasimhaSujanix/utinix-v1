"""Tier-0 rules that a label or a glued prefix decides (#93, I-6).

``tier0`` finds numbers by their own shape. This module finds the ones a label makes personal:
a consumer number after "Consumer No", "IVRS", "सेवा संख्या" or ``consumer_no=``; an Aadhaar
number after "Aadhaar"/"UID" even when its check digit is wrong (a mistyped number is still
personal); a PAN after "PAN"; and mobile numbers in every layout bills and forms print, also
with a letter touching them ("Mob9876543210"). Where unsure, it masks (I-6).

Every rule takes the *folded* text (``fold.fold``: same length, ASCII digits, plain dashes and
spaces) and yields ``(start, end, kind)``. Each pattern holds only bounded gaps and is tried
once per start, so a rule is linear in the text however long a run of spaces or colons is.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Iterator

from utinix.shield.ports import IdentifierKind

K = IdentifierKind
type Candidate = tuple[int, int, IdentifierKind]

_LABEL_WINDOW = 30  # a label within this many characters of a number makes it personal
# Digit groups: nothing, one or two spaces, or one of - / . _ with up to two spaces either side.
_G = r"(?:[ \t]{0,2}[-/._][ \t]{0,2}|[ \t]{1,2})?"
_GA = r"(?:[ \t]{0,2}[-/._,:|][ \t]{0,2}|[ \t]{1,2})?"  # Aadhaar also uses , : |
_LD = r"(?<![0-9])(?<![0-9][.,])"  # a letter may touch the number, another digit may not
_RD = r"(?![0-9])(?![.,][0-9])"
_HEX_RUN = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{32,}")  # a hash, not a person


def _every_start(body: str, flags: int = 0) -> re.Pattern[str]:
    """Every candidate at every start, overlaps included, as group ``c``: one bounded match
    attempt per position, so a rejected candidate never hides one that starts inside it."""
    return re.compile(r"(?=(?P<c>" + body + r"))", flags)


class _Where:
    """Where a pattern occurs, found once per text; ``near`` then costs O(log n)."""

    def __init__(self, pattern: re.Pattern[str], text: str) -> None:
        self.starts = [m.start() for m in pattern.finditer(text)]

    def near(self, start: int, end: int) -> bool:
        i = bisect.bisect_left(self.starts, start - _LABEL_WINDOW)
        return i < len(self.starts) and self.starts[i] <= end + _LABEL_WINDOW


class _Hashes:
    """The 32+ character hex runs (MD5, SHA, dashless UUID) of a text; ``inside`` is O(log n)."""

    def __init__(self, text: str) -> None:
        self.spans = [m.span() for m in _HEX_RUN.finditer(text)]
        self.starts = [s for s, _ in self.spans]

    def inside(self, start: int, end: int) -> bool:
        i = bisect.bisect_right(self.starts, start) - 1
        return i >= 0 and self.spans[i][1] >= end


# --- Aadhaar and VID: a label decides, whatever the check digit says -------------------------

_AADHAAR_WORDS = (
    r"aadhaa?r|adhaar|\buidai\b|\buid\b|\bvid\b|virtual\s+id|\u0906\u0927\u093e\u0930"
    r"|\u0c06\u0c27\u0c3e\u0c30\u0c4d"
)
_AADHAAR_LABEL = re.compile(_AADHAAR_WORDS, re.IGNORECASE)
_AADHAAR_GROUPS = _every_start(  # 4-4-4 (never starts 0 or 1) or a 16-digit VID; label near
    _LD + r"(?:[2-9][0-9]{3}" + _GA + r"[0-9]{4}" + _GA + r"[0-9]{4}(?:" + _GA + r"[0-9]{4})?"
    r"|[0-9]{4}" + _GA + r"[0-9]{4}" + _GA + r"[0-9]{4}" + _GA + r"[0-9]{4})" + _RD
)
# A label, then 12 to 16 digits in ANY grouping ("Aadhaar 23 4567 8901 24").
_AFTER_LABEL = re.compile(
    r"(?:aadhaa?r|adhaar|\buid\b|\bvid\b|\u0906\u0927\u093e\u0930|\u0c06\u0c27\u0c3e\u0c30\u0c4d)"
    r"[^0-9\n]{0,16}?(?P<v>[2-9](?:[ \t./,:|-]{0,3}[0-9]){11,15})(?![0-9])",
    re.IGNORECASE,
)
# A label glued to the number: "AadhaarNo234567890124", "UID:234567890124".
_GLUED_LABEL = re.compile(
    r"(?:aadhaa?r|adhaar|uid|vid)(?:no|number)?[.:#]?(?P<v>[2-9][0-9]{11}(?:[0-9]{4})?)(?![0-9])",
    re.IGNORECASE,
)


def aadhaar_labelled(work: str) -> Iterator[Candidate]:
    where = _Where(_AADHAAR_LABEL, work)
    for m in _AADHAAR_GROUPS.finditer(work):
        if where.near(m.start("c"), m.end("c")):
            yield m.start("c"), m.end("c"), K.AADHAAR
    for pattern in (_AFTER_LABEL, _GLUED_LABEL):
        for m in pattern.finditer(work):
            yield m.start("v"), m.end("v"), K.AADHAAR


# --- Mobile numbers: every layout, a letter may touch ----------------------------------------

_MOBILE = _every_start(
    r"(?<![0-9+])(?<![0-9][.,])"
    r"(?P<prefix>(?:\+|00)?91[ \t.\-]{0,2}|\(\+?91\)[ \t]{0,2}|0)?"
    r"(?P<number>\([6-9][0-9]{2}\)" + _G + r"[0-9]{3}" + _G + r"[0-9]{4}"  # (987) 654 3210
    r"|[6-9](?:[0-9]{9}"  # 10 unbroken
    r"|[0-9]{4}" + _G + r"[0-9]{5}"  # 5-5
    r"|[0-9]{2}" + _G + r"[0-9]{3}" + _G + r"[0-9]{4}"  # 3-3-4
    r"|[0-9]{3}" + _G + r"[0-9]{3}" + _G + r"[0-9]{3}"  # 4-3-3
    r"|[0-9]" + _G + r"[0-9]{2}" + _G + r"[0-9]{2}" + _G + r"[0-9]{2}" + _G + r"[0-9]{2}"
    r"))" + _RD
)
_MOBILE_LABEL = re.compile(
    r"mobile|\bmob\b|phone|\bph\b|\btel\b|\bcell\b|contact|whats\s?app|\bcall\b|helpline"
    r"|\bm\s*:|\u092e\u094b\u092c\u093e\u0907\u0932|\u092b\u093c?\u094b\u0928"
    r"|\u0c2b\u0c4b\u0c28\u0c4d|\u0c2e\u0c4a\u0c2c\u0c48\u0c32\u0c4d",
    re.IGNORECASE,
)


def mobile_layouts(work: str) -> Iterator[Candidate]:
    where = _Where(_MOBILE_LABEL, work)
    hashes = _Hashes(work)
    for m in _MOBILE.finditer(work):
        start, end = m.start("c"), m.end("c")
        if hashes.inside(start, end) and not where.near(start, end):
            continue  # ten digits inside a hash
        yield start, end, K.PHONE


# --- PAN: any case or separated groups when a "PAN" label is near, or glued to it -------------

_PAN_SEP = r"(?:[ \t]?[-/.][ \t]?|[ \t])?"
_PAN_SHAPE = r"[A-Za-z]{3}[PCHFATBLJGEpchfatbljge][A-Za-z][0-9]{4}[A-Za-z]"
_PAN_SPLIT = re.compile(
    r"(?<![0-9A-Za-z])[A-Za-z]{3}[PCHFATBLJGEpchfatbljge][A-Za-z]" + _PAN_SEP
    + r"[0-9]{4}" + _PAN_SEP + r"[A-Za-z](?![0-9A-Za-z])"
)  # fmt: skip
_PAN_LABEL = re.compile(r"\bpan\b|\bp\.a\.n\b|\u092a\u0948\u0928", re.IGNORECASE)
_PAN_GLUED = re.compile(
    r"pan(?:no|number)?[.:#\-]?[ \t]?(?P<v>" + _PAN_SHAPE + r")(?![0-9A-Za-z])", re.IGNORECASE
)
_PAN_LOOSE = _every_start(r"(?<![0-9])" + _PAN_SHAPE + r"(?![0-9A-Za-z])")


def pan_labelled(work: str) -> Iterator[Candidate]:
    where = _Where(_PAN_LABEL, work)
    for m in _PAN_SPLIT.finditer(work):
        if where.near(m.start(), m.end()):
            yield m.start(), m.end(), K.PAN
    for m in _PAN_GLUED.finditer(work):
        yield m.start("v"), m.end("v"), K.PAN
    for m in _PAN_LOOSE.finditer(work):  # "RameshABCPE1234F PAN"
        if where.near(m.start("c"), m.end("c")):
            yield m.start("c"), m.end("c"), K.PAN


# --- Consumer, service and account numbers: anchored on the label every bill prints -----------

_NUMBER_WORD = r"(?:no|nos|number|num|id|code|ref|reference|#)"
# Between label words: up to 3 spaces, nothing (camelCase "consumerNo"), or one "_" or "-".
_JOIN = r"(?:[ \t]{0,3}|[_-])"
_HI_NUMBER = (  # सं./संख्या/क्रमांक/क्र./नंबर/नम्बर/नं.
    r"(?:\u0938\u0902\u0916\u094d\u092f\u093e|\u0915\u094d\u0930\u092e\u093e\u0902\u0915"
    r"|\u0928\u0902\u092c\u0930|\u0928\u092e\u094d\u092c\u0930|\u0938\u0902\.?"
    r"|\u0928\u0902\.?|\u0915\u094d\u0930\.?)"
)
_HI_SUBJECT = (  # उपभोक्ता, ग्राहक, सेवा, सर्विस, कनेक्शन
    r"(?:\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e|\u0917\u094d\u0930\u093e\u0939\u0915"
    r"|\u0938\u0947\u0935\u093e|\u0938\u0930\u094d\u0935\u093f\u0938"
    r"|\u0915\u0928\u0947\u0915\u094d\u0936\u0928)"
)
_TE_NUMBER = (  # నంబర్/నంబరు/సంఖ్య/నెం.
    r"(?:\u0c28\u0c02\u0c2c\u0c30(?:\u0c4d|\u0c41)|\u0c38\u0c02\u0c16\u0c4d\u0c2f"
    r"|\u0c28\u0c46\u0c02\.?)"
)
_TE_SUBJECT = (  # సర్వీస్/సర్వీసు, వినియోగదారు(ని), కన్స్యూమర్, కనెక్షన్
    r"(?:\u0c38\u0c30\u0c4d\u0c35\u0c40\u0c38(?:\u0c41|\u0c4d)?"
    r"|\u0c35\u0c3f\u0c28\u0c3f\u0c2f\u0c4b\u0c17\u0c26\u0c3e\u0c30\u0c41(?:\u0c28\u0c3f)?"
    r"|\u0c15\u0c28\u0c4d\u0c38\u0c4d\u0c2f\u0c42\u0c2e\u0c30\u0c4d"
    r"|\u0c15\u0c28\u0c46\u0c15\u0c4d\u0c37\u0c28\u0c4d)"
)
# "Consumer", "IVRS" and "service connection" may stand alone ("TNEB consumer 09-123-4567");
# every other word needs No/Number/ID after it, so "ca. 150000 units" is left alone.
_CONSUMER_LABEL = (
    r"(?:(?:consumer|ivrs|(?:service|contract)" + _JOIN + r"(?:connection|conn\.?|account))"
    r"(?:" + _JOIN + r"(?:connection|account))?\.?" + _JOIN
    + r"(?:" + _NUMBER_WORD + r"\.?(?:" + _JOIN + _NUMBER_WORD + r"\.?)?)?"
    r"|(?:customer|account|acct|connection|conn|cons|service(?:" + _JOIN + r"conn\.?)?"
    r"|meter|s\.?[ \t]?c|u\.?s\.?c|ca|k|bp|cin|a/c)\.?" + _JOIN + _NUMBER_WORD + r"\.?"
    r"|" + _HI_SUBJECT + r"[ \t]{0,3}" + _HI_NUMBER
    + r"|" + _TE_SUBJECT + r"[ \t]{0,3}" + _TE_NUMBER + r")"
)  # fmt: skip
# Between label and value: a closing quote or tag end, an optional bracket ("(USC)"), an
# optional "is", then up to four separators with up to two spaces each (":", "::", ":-", "=").
_GAP = (
    r"[\"'>]?[ \t]{0,3}(?:\([^()\n]{0,24}\)[ \t]{0,3})?(?:is[ \t]{1,3})?"
    r"(?:[:;|=#>\"'\-][ \t]{0,2}){0,4}"
)
_CONSUMER = _every_start(
    r"(?<![0-9A-Za-z])" + _CONSUMER_LABEL + _GAP
    + r"(?P<v>[A-Za-z]{0,4}[0-9]+(?:(?:[ \t]?[-/][ \t]?|[ \t])[0-9]+){0,6}[A-Za-z]?)"
    r"(?![0-9A-Za-z])(?![.,][0-9])",
    re.IGNORECASE,
)  # fmt: skip
_FISCAL = re.compile(r"(?:(?:19|20)[0-9]{2}-[0-9]{2}(?:[ \t]+|$))+")


def consumer_labelled(work: str) -> Iterator[Candidate]:
    for m in _CONSUMER.finditer(work):
        value = m["v"]
        digits = sum(ch.isdigit() for ch in value)
        letters = sum(ch.isalpha() for ch in value)
        if _FISCAL.fullmatch(value + " "):  # "Consumer 2024-25 2025-26": fiscal years
            continue
        if 6 <= digits <= 24 or (letters and digits >= 5):
            # An "account no" label also lands here; tier0's digit-run rule names bank accounts.
            yield m.start("v"), m.end("v"), K.CONSUMER_NUMBER
