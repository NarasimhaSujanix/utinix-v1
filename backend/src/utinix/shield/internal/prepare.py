"""Input layer 1: a scan view of the masked text, hidden payloads, script and language.

The scan view is for classifiers only. It folds full-width letters (NFKC), drops joiners and maps
Cyrillic or Greek look-alikes inside Latin words to Latin ("ignore" spelt with a Cyrillic i).
Input checks run after masking, so it holds masked text only (I-6).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from urllib.parse import unquote

from utinix.shield.internal.tier0 import HIDDEN_MARK
from utinix.shield.ports import InputRequest, LanguageGuess

_LOOKALIKES = {  # Cyrillic and Greek letters that read as Latin
    0x0430: "a", 0x0435: "e", 0x043E: "o", 0x0440: "p", 0x0441: "c", 0x0443: "y", 0x0445: "x",
    0x0456: "i", 0x0458: "j", 0x0455: "s", 0x0410: "A", 0x0412: "B", 0x0415: "E", 0x041A: "K",
    0x041C: "M", 0x041D: "H", 0x041E: "O", 0x0420: "P", 0x0421: "C", 0x0422: "T", 0x0425: "X",
    0x03B1: "a", 0x03BF: "o", 0x03C1: "p", 0x03BD: "v", 0x03B9: "i", 0x039F: "O", 0x0391: "A",
}  # fmt: skip
_FOLD = str.maketrans(_LOOKALIKES)
_BIDI = frozenset([*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x200E, 0x200F, 0x061C])
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=])")
_PERCENT = re.compile(r"(?:%[0-9A-Fa-f]{2}){4,}")
_MIXED = re.compile(r"\S*[A-Za-z]\S*")
_SCRIPTS = (
    (0x0900, 0x097F, "Deva"), (0x0980, 0x09FF, "Beng"), (0x0A00, 0x0A7F, "Guru"),
    (0x0A80, 0x0AFF, "Gujr"), (0x0B00, 0x0B7F, "Orya"), (0x0B80, 0x0BFF, "Taml"),
    (0x0C00, 0x0C7F, "Telu"), (0x0C80, 0x0CFF, "Knda"), (0x0D00, 0x0D7F, "Mlym"),
    (0x0600, 0x06FF, "Arab"), (0x1C50, 0x1C7F, "Olck"), (0xABC0, 0xABFF, "Mtei"),
    (0x0041, 0x024F, "Latn"), (0x0370, 0x03FF, "Grek"), (0x0400, 0x052F, "Cyrl"),
)  # fmt: skip
_SCRIPT_LANGUAGE = {
    "Deva": "hi", "Beng": "bn", "Guru": "pa", "Gujr": "gu", "Orya": "or", "Taml": "ta",
    "Telu": "te", "Knda": "kn", "Mlym": "ml", "Arab": "ur", "Olck": "sat", "Mtei": "mni",
}  # fmt: skip
_SHARE = 0.2  # share of letters for a second script to count
_HINGLISH = frozenset(
    {"hai", "hain", "nahi", "kya", "mera", "meri", "mujhe", "kyun", "karo", "kaise", "batao", "aur"}
)


@dataclass(frozen=True, slots=True)
class Prepared:
    scan_text: str = field(repr=False)
    hidden: tuple[str, ...] = field(repr=False)
    script: str | None
    mixed_scripts: bool
    signals: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class PreparedInput:
    """What input rails receive: the request, its scan view and its language."""

    request: InputRequest
    prepared: Prepared
    language: LanguageGuess


def prepare(text: str) -> Prepared:
    signals: Counter[str] = Counter()
    signals["bidi_controls"] = sum(ord(c) in _BIDI for c in text)
    signals["hidden_text"] = text.count(HIDDEN_MARK)
    hidden = _decode_payloads(text)
    signals["encoded_payloads"] = len(hidden)
    scan = unicodedata.normalize("NFKC", text).translate({0x200C: None, 0x200D: None})
    scan = "".join(ch for ch in scan if ord(ch) not in _BIDI)

    def fold(m: re.Match[str]) -> str:
        folded = m[0].translate(_FOLD)
        signals["mixed_script_tokens"] += folded != m[0]
        return folded

    scan = _MIXED.sub(fold, scan)
    script, mixed = _script_profile(text)
    counts = MappingProxyType({k: v for k, v in signals.items() if v})
    return Prepared(scan, tuple(hidden), script, mixed, counts)


def guess_language(prepared: Prepared) -> LanguageGuess:
    """Script-based fallback when no language identifier (IndicLID) is wired in."""
    if prepared.script is None:
        return LanguageGuess("und", 0.0, "script")
    if prepared.script != "Latn":
        return LanguageGuess(_SCRIPT_LANGUAGE.get(prepared.script, "und"), 0.6, "script")
    words = set(prepared.scan_text.lower().split())
    if len(words & _HINGLISH) >= 2:
        return LanguageGuess("hi-Latn", 0.5, "script")
    return LanguageGuess("en", 0.5, "script")


def _decode_payloads(text: str) -> list[str]:
    found: list[str] = []
    for m in _BASE64.finditer(text):
        try:
            decoded = base64.b64decode(m[0] + "=" * (-len(m[0]) % 4), validate=True).decode()
        except (binascii.Error, UnicodeDecodeError):
            continue
        if len(decoded) >= 8 and all(c.isprintable() or c.isspace() for c in decoded):
            found.append(decoded)
    found.extend(unquote(m[0]) for m in _PERCENT.finditer(text) if unquote(m[0]) != m[0])
    return found


def _script_profile(text: str) -> tuple[str | None, bool]:
    counts: Counter[str] = Counter()
    for ch in text:
        if ch.isalpha() or unicodedata.category(ch).startswith("M"):
            cp = ord(ch)
            counts[next((s for lo, hi, s in _SCRIPTS if lo <= cp <= hi), "Zyyy")] += 1
    if not counts:
        return None, False
    total = sum(counts.values())
    ranked = counts.most_common()
    mixed = len(ranked) > 1 and ranked[1][1] >= _SHARE * total
    indic = [(s, n) for s, n in ranked if s in _SCRIPT_LANGUAGE and n >= _SHARE * total]
    return (indic[0][0] if indic else ranked[0][0]), mixed  # an Indian script wins in mixed chat
