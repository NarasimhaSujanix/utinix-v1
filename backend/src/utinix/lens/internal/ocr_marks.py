"""Which regions a reader "read" but nobody wrote: signatures, stamps and logos.

Handwritten notes are often labelled pictures by the layout model, so pictures are read too
(`deploy/lens/ocr/service.py`). The vision model answers for every picture, and for one with
no words in it the answer is an invention: a signature came back as "MMMM", as a formula, as
Tibetan syllables or as a row of dandas. Indexed, those are words the document never said.

Two rules, checked on 46 mixed pages and 40 pictures without text:

- a region labelled a picture must look like writing: a few letters or digits, in a script the
  product reads, more than one letter over and over, and no formula;
- a region labelled text is dropped only when nothing in it could be the document's:
  punctuation alone, or short text wholly in a script of no language served. A page that is
  really in such a script holds more of it, and is left whole for the gate to refuse, as is
  what a broken decoder leaves (replacement characters are symbols, not punctuation).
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
_FORMULA: Final = re.compile(r"\\[a-zA-Z]{2,}")


def _scripts(text: str) -> list[str]:
    return [script for ch in text if (script := script_of(ch)) is not None]


def _is_scribble(text: str, scripts: Sequence[str]) -> bool:
    digits = sum(ch.isdigit() for ch in text)
    if len(scripts) + digits < MIN_PICTURE_CHARS or _FORMULA.search(text):
        return True
    if "other" in scripts:
        return True
    latin = {ch.casefold() for ch in text if ch.isalpha()}
    return not digits and set(scripts) == {"latin"} and len(latin) <= 2


def drop_marks(regions: Sequence[OcrRegion]) -> tuple[OcrRegion, ...]:
    """`regions` without the ones that are a mark and not writing. Tables are never dropped."""
    scripts = [_scripts(region.content) for region in regions]
    foreign_page = sum(s.count("other") for s in scripts) >= MIN_LETTERS_FOR_SCRIPT
    kept: list[OcrRegion] = []
    for region, found in zip(regions, scripts, strict=True):
        text = region.content
        if region.label in PICTURE_LABELS:
            mark = _is_scribble(text, found)
        elif foreign_page or region.label == "table":
            mark = False
        elif found:
            mark = set(found) == {"other"}
        else:
            mark = all(ch.isspace() or unicodedata.category(ch)[0] == "P" for ch in text)
        if not mark:
            kept.append(region)
    return tuple(kept)
