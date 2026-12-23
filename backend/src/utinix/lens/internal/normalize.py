"""Text normalization applied to every extracted block, whatever the format.

NFKC folds full-width digits and ligatures and leaves Devanagari and Telugu readable. Control
and format characters are removed because zero-width splitters and bidi overrides can hide an
identifier or an instruction from the masking and injection screens. ZWJ and ZWNJ stay only
between two Indic letters, where they shape a conjunct. Hyphenated line breaks are joined when
they are word wraps and kept when they are compounds. Whitespace is collapsed.
"""

from __future__ import annotations

import re
import unicodedata

_KEEP_FORMAT = frozenset({"\u200c", "\u200d"})  # ZWNJ/ZWJ shape Indic conjuncts (only there)
# A hyphen at a line end. PDFium reports a word-wrap hyphen as U+0002 and U+00AD is a soft
# hyphen: both always join with no hyphen. A hard hyphen ("-", U+2010) is ambiguous:
# "consump-\ntion" is a wrap, while "LT-\nindustrial", "11-\nkV", "self-\nfinancing" and
# "high-\nvoltage-level" are compounds. See _join_hyphen_break.
_HYPHEN_BREAK = re.compile(r"(?<=\w)(?P<mark>[-\u2010\u00ad\x02])[ \t]*\n[ \t]*(?P<next>\w)")
_SOFT_HYPHENS = "\u00ad\x02"
# Words written with a hyphen after them far more often than split by a wrap.
_COMPOUND_PREFIXES = frozenset({"self", "non", "cross", "well", "half", "quasi", "semi"})
_LEFT_WORD_REACH = 64  # bounded look-back: the join stays linear in the text


def _join_hyphen_break(m: re.Match[str]) -> str:
    """The text that replaces `<hyphen><line break><next letter>`.

    A hard hyphen is dropped only for a lower-case Latin word fragment followed by a lower-case
    letter. It is kept (no space) after an upper-case letter or a digit (LT-, 11-), after a
    compound prefix, inside a word that already has a hyphen, and before an upper-case letter
    or a digit (Sub-Station, 2023-24). Any other script keeps the break as a space.
    """
    mark, nxt = m["mark"], m["next"]
    if mark in _SOFT_HYPHENS:
        return nxt
    text, start = m.string, m.start()
    i = start
    stop = max(0, start - _LEFT_WORD_REACH)
    while i > stop and (text[i - 1].isalnum() or text[i - 1] in "-_"):
        i -= 1
    left = text[i:start]
    word = left.rsplit("-", 1)[-1]
    j = m.end()
    reach = min(len(text), j + _LEFT_WORD_REACH)
    while j < reach and (text[j].isalnum() or text[j] == "_"):
        j += 1
    hyphen_after = j < len(text) and text[j] == "-"  # "high-\nvoltage-level"
    if "a" <= nxt <= "z":
        wrap = (
            word.isascii()
            and word.isalpha()
            and word[-1].islower()
            and "-" not in left
            and not hyphen_after
            and word.lower() not in _COMPOUND_PREFIXES
        )
        return nxt if wrap else mark + nxt
    if nxt.isascii() and nxt.isalnum():
        return mark + nxt
    return m.group(0)


def _indic(ch: str) -> bool:
    return "\u0900" <= ch <= "\u0dff"


def clean_text(text: str) -> str:
    """NFKC, control and format characters out, hyphen breaks joined, whitespace collapsed.

    ZWJ/ZWNJ survive only BETWEEN two Indic letters; anywhere else ("Ig\\u200dnore",
    "2345\\u200d6789") they go.
    """
    text = _HYPHEN_BREAK.sub(_join_hyphen_break, unicodedata.normalize("NFKC", text))
    out: list[str] = []
    last = len(text) - 1
    for i, ch in enumerate(text):
        if ch in _KEEP_FORMAT:
            if 0 < i < last and _indic(text[i - 1]) and _indic(text[i + 1]):
                out.append(ch)
        elif ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf"):
            out.append(ch)
    return " ".join("".join(out).split())
