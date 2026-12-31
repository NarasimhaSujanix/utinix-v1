"""Which regions a reader "read" but nobody wrote: signatures, stamps and logos.

Handwritten notes are often labelled pictures by the layout model, so pictures are read too
(`deploy/lens/ocr/service.py`). The vision model answers for every picture, and for one with
no words in it the answer is an invention: a signature came back as "MMMM", as a formula, as
Tibetan syllables or as a row of dandas. Indexed, those are words the document never said.

Two rules, checked on 46 mixed pages and 40 pictures without text:

- a region labelled a picture must look like writing once its formulas are taken out: a few
  letters or digits, mostly in scripts the product reads, and more than two letters over and
  over. One symbol (a tick, an ohm sign) never costs a note the words around it, and a short
  answer on a form (`OK`, `No`, `Off`, `ना`) is writing however short it is;
- a region labelled text is dropped only when nothing in it could be the document's:
  punctuation alone, or short text wholly in a script of no language served. A page that is
  really in such a script holds more of it, and is left whole for the gate to refuse, as is
  what a broken decoder leaves (replacement characters are symbols, not punctuation). Where
  such text is all the page holds, it is kept: dropping it would report a blank page.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from typing import Final

from utinix.lens.internal.ocr_quality import MIN_LETTERS_FOR_SCRIPT, script_of
from utinix.lens.ports import OcrRegion

PICTURE_LABELS: Final = frozenset({"image", "header_image", "footer_image", "seal"})
MIN_PICTURE_CHARS: Final = 3
SHORT_ANSWERS: Final = frozenset({"ok", "no", "na", "on", "off", "all"})
"""The Latin words kept in a picture though they are short. A list and not a shape, because what
the reader invents for a picture without words is Latin too: `O` for a logo, `DO` for a photo."""
_COMMAND: Final = re.compile(r"\\[a-zA-Z]{2,}")
_MATH: Final = re.compile(r"\$[^$]*\$")
_AMOUNT: Final = re.compile(r"\u20b9\s{0,4}\d")


def _is_symbol(ch: str) -> bool:
    """A Greek letter or the ohm sign: on a utility's page a unit or a quantity, not a script."""
    return "\u0370" <= ch <= "\u03ff" or ch == "\u2126"


def _without_formulas(text: str) -> str:
    """`text` less its LaTeX. Dollar signs with no command between them are left alone."""
    if _COMMAND.search(text) is None:
        return text
    text = _MATH.sub(lambda found: " " if _COMMAND.search(found[0]) else found[0], text)
    return _COMMAND.sub(" ", text)


def _scripts(text: str) -> list[str]:
    return [s for ch in text if not _is_symbol(ch) and (s := script_of(ch)) is not None]


def _is_short_answer(text: str) -> bool:
    """Is `text` one short word that a form takes as an answer, such as `OK`, `Off` or `ना`?

    A Latin word is one only if it is in `SHORT_ANSWERS`. A word in another script served is one
    when it starts with a letter and holds two different characters: `ना` is a letter and its
    vowel sign. No invention in such a script was seen on the pages the rules were checked on.
    """
    words = "".join(ch for ch in text if unicodedata.category(ch)[0] != "P").split()
    if len(words) != 1:
        return False
    word = words[0]
    scripts = {script_of(ch) for ch in word}
    if scripts == {"latin"}:
        return word.casefold() in SHORT_ANSWERS
    return (
        len(scripts) == 1
        and not scripts & {None, "other"}
        and len(set(word)) > 1
        and unicodedata.category(word[0])[0] == "L"
    )


def _is_scribble(text: str) -> bool:
    text = _without_formulas(text)
    scripts = _scripts(text)
    digits = sum(ch.isdigit() for ch in text)
    if len(scripts) + digits < MIN_PICTURE_CHARS:
        return _AMOUNT.search(text) is None and not _is_short_answer(text)
    if scripts.count("other") * 2 > len(scripts):
        return True
    latin = {ch.casefold() for ch in text if ch.isalpha()}
    few = not digits and set(scripts) == {"latin"} and len(latin) <= 2
    return few and not _is_short_answer(text)


def drop_marks(regions: Sequence[OcrRegion]) -> tuple[OcrRegion, ...]:
    """`regions` without the ones that are a mark and not writing. Tables are never dropped."""
    scripts = [_scripts(region.content) for region in regions]
    foreign_page = sum(s.count("other") for s in scripts) >= MIN_LETTERS_FOR_SCRIPT
    kept: list[OcrRegion] = []
    foreign: list[OcrRegion] = []
    for region, found in zip(regions, scripts, strict=True):
        text = region.content
        if region.label in PICTURE_LABELS:
            mark = _is_scribble(text)
        elif foreign_page or region.label == "table":
            mark = False
        elif found:
            mark = set(found) == {"other"}
            if mark:
                foreign.append(region)
        else:
            mark = all(ch.isspace() or unicodedata.category(ch)[0] == "P" for ch in text)
        if not mark:
            kept.append(region)
    return tuple(kept or foreign)
