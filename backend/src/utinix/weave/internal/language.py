"""Which language a question or answer is written in, by script (#76).

Pure, deterministic, no I/O. Used by the generator adapter to pin the answer schema's
``language`` field to the question's language, and by the FSM to catch a model that
declared the right code but wrote the answer body in another script.

Devanagari resolves to ``hi`` — the utility's main Devanagari language. A caller who
needs Marathi specifically should route by group membership, not by script.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, Literal

Lang = Literal["hi", "ta", "te", "kn", "ml", "bn", "gu", "or", "pa", "en"]

LANGUAGE_CODES: Final[tuple[Lang, ...]] = (
    "hi",
    "ta",
    "te",
    "kn",
    "ml",
    "bn",
    "gu",
    "or",
    "pa",
    "en",
)

LANGUAGE_NAMES: Final[Mapping[Lang, str]] = {
    "hi": "Hindi",
    "ta": "Tamil",
    "te": "Telugu",
    "kn": "Kannada",
    "ml": "Malayalam",
    "bn": "Bengali",
    "gu": "Gujarati",
    "or": "Odia",
    "pa": "Punjabi",
    "en": "English",
}

# Ordered by Unicode block; lookup is linear but the list is short.
_SCRIPT_RANGES: Final[tuple[tuple[int, int, Lang], ...]] = (
    (0x0900, 0x097F, "hi"),  # Devanagari (Hindi, Marathi, Sanskrit; we resolve to Hindi)
    (0x0980, 0x09FF, "bn"),  # Bengali
    (0x0A00, 0x0A7F, "pa"),  # Gurmukhi
    (0x0A80, 0x0AFF, "gu"),  # Gujarati
    (0x0B00, 0x0B7F, "or"),  # Odia
    (0x0B80, 0x0BFF, "ta"),  # Tamil
    (0x0C00, 0x0C7F, "te"),  # Telugu
    (0x0C80, 0x0CFF, "kn"),  # Kannada
    (0x0D00, 0x0D7F, "ml"),  # Malayalam
)


def detect_language(text: str) -> Lang:
    """Return the dominant language code of ``text``, or ``"en"`` when none is Indic.

    Rules:
    - count characters in each Indic Unicode block and count ASCII letters separately;
    - the winning Indic block must have strictly more characters than the ASCII letter
      count — this is what keeps "What is the बिल charge?" English and lets "DTR का
      भार वितरण कैसे होता है?" be Hindi;
    - ties break to English, the utility's working language.
    """
    counts: dict[Lang, int] = {}
    ascii_letters = 0
    for ch in text:
        code = ord(ch)
        if 0x0900 <= code <= 0x0D7F:
            for lo, hi, lang in _SCRIPT_RANGES:
                if lo <= code <= hi:
                    counts[lang] = counts.get(lang, 0) + 1
                    break
        elif (0x41 <= code <= 0x5A) or (0x61 <= code <= 0x7A):
            ascii_letters += 1
    if not counts:
        return "en"
    best_lang, best_count = max(counts.items(), key=lambda kv: kv[1])
    if best_count <= ascii_letters:
        return "en"
    return best_lang
