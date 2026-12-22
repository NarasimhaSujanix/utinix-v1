"""A same-length fold of text, for matching identifiers (#93, I-6).

Tier-0 rules match on a folded copy that has exactly one character for each character of the
input, so every match offset is also an offset into the input. That lets a caller mask the
text it holds (a document block, a table cell) without first rewriting it.

The fold maps:
- every Unicode decimal digit (Devanagari, Bengali, Telugu...) to its ASCII digit;
- every dash variant (U+2010-2015, minus, small and full-width hyphens) to "-". NFKC does not
  fold the en dash that Word autocorrects " - " into;
- a middle dot or a bullet to ".";
- every invisible format character (ZWSP, ZWNJ, ZWJ, word joiner, BOM, soft hyphen, tag
  characters) and every Unicode space (no-break, thin...) to a plain space, so an invisible
  character between digit groups reads as an ordinary separator.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import unicodedata

_DASHES = frozenset("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d")
_DOTS = frozenset("\u00b7\u2022\u2027\u2219\u22c5\u30fb")


class _FoldTable(dict[int, int]):
    """A ``str.translate`` table filled on first sight of each code point: linear, cached."""

    def __missing__(self, cp: int) -> int:
        ch = chr(cp)
        if ch in _DASHES:
            out = ord("-")
        elif ch in _DOTS:
            out = ord(".")
        elif ch != " " and unicodedata.category(ch) in ("Cf", "Zs"):
            out = ord(" ")
        elif ch.isdecimal() and not ch.isascii():
            out = ord(str(unicodedata.digit(ch)))
        else:
            out = cp
        self[cp] = out
        return out


_TABLE = _FoldTable()


def fold(text: str) -> str:
    """``text`` with look-alike digits, dashes, dots and spaces folded; the same length."""
    return text if text.isascii() else text.translate(_TABLE)
