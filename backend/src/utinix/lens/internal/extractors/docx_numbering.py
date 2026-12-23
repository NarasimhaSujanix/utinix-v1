"""Word's automatic numbering, resolved the way Word renders it (KN-06).

A paragraph's text in a .docx leaves out "3.2.1", "(a)" and "Chapter I" when they come from
`numbering.xml`, and for statutes and regulations those numbers are the clause citations. This
module turns `numbering.xml` into labels. It is a pure function module: it reads an already
parsed `w:numbering` element and an (numId, ilvl) pair, imports nothing but the standard
library and never parses XML itself, so a DOCX reader decides how untrusted XML is parsed.

What it follows, because Word does:

- Counters belong to the abstractNum, not the numId. Two lists on one abstractNum continue each
  other (the second list does not restart at 1).
- A num with a `startOverride` restarts that level and the ones below it the first time the num
  is used. A `lvlOverride` may also carry a whole replacement `lvl`.
- A level resets every level below it.
- `isLgl` renders every level of the label as a decimal ("1.1", not "I.1").
- An empty numbered paragraph still takes a number, so callers must ask for its label before
  they skip it.
- Bullets and `none` add no label.

Nothing here logs or raises: numbers and clause text are document content (I-1).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Protocol

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class XmlNode(Protocol):
    """The slice of an ElementTree or lxml element that this module reads."""

    def get(self, key: str, default: None = None, /) -> str | None: ...
    def find(self, path: str, /) -> XmlNode | None: ...
    def iter(self, tag: str, /) -> Iterator[XmlNode]: ...


@dataclass(frozen=True, slots=True)
class _Level:
    fmt: str
    text: str
    start: int
    legal: bool
    restart: int | None = None  # lvlRestart: last level (1-based) that restarts it; 0 never
    pstyle: str | None = None  # the style linked to this level


_ROMAN = (
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
)


def _roman(n: int) -> str:
    out = ""
    for value, digits in _ROMAN:
        while n >= value:
            out, n = out + digits, n - value
    return out


def _letters(n: int) -> str:
    """1 -> a, 26 -> z, 27 -> aa (Word repeats the letter)."""
    return chr(ord("a") + (n - 1) % 26) * ((n - 1) // 26 + 1)


def format_number(fmt: str, n: int) -> str:
    """One counter value in a Word `numFmt`; an unknown format falls back to decimal."""
    if fmt == "decimalZero":
        return f"{n:02d}"
    if fmt == "lowerLetter":
        return _letters(n)
    if fmt == "upperLetter":
        return _letters(n).upper()
    if fmt == "lowerRoman":
        return _roman(n)
    if fmt == "upperRoman":
        return _roman(n).upper()
    return str(n)


def _int(raw: str | None, default: int) -> int:
    try:
        return int(raw) if raw is not None else default
    except ValueError:
        return default


def _attr(node: XmlNode | None) -> str | None:
    return node.get(f"{W}val") if node is not None else None


def _restart(node: XmlNode | None) -> int | None:
    raw = _attr(node)
    return _int(raw, 0) if raw is not None else None


def _levels_from(lvls: Iterable[XmlNode]) -> dict[int, _Level]:
    out: dict[int, _Level] = {}
    for lvl in lvls:

        def val(name: str, default: str, lvl: XmlNode = lvl) -> str:
            node = lvl.find(f"{W}{name}")
            return (node.get(f"{W}val") if node is not None else None) or default

        legal = lvl.find(f"{W}isLgl")
        out[_int(lvl.get(f"{W}ilvl"), 0)] = _Level(
            fmt=val("numFmt", "decimal"),
            text=val("lvlText", ""),
            start=_int(val("start", "1"), 1),
            legal=legal is not None and legal.get(f"{W}val") not in ("0", "false"),
            restart=_restart(lvl.find(f"{W}lvlRestart")),
            pstyle=_attr(lvl.find(f"{W}pStyle")),
        )
    return out


class DocxNumbering:
    """The numbering of one document; one instance counts one pass over its paragraphs.

    `label` has state (the counters), so ask for each numbered paragraph's label once, in
    document order, empty paragraphs included.
    """

    def __init__(self) -> None:
        self._levels: dict[str, dict[int, _Level]] = {}
        self._counters: dict[str, dict[int, int]] = {}
        self._abstract_of: dict[str, str] = {}  # numId -> abstractNum: the counter key
        self._restarts: dict[str, list[int]] = {}  # numId -> levels its startOverride restarts
        self._started: set[str] = set()

    @classmethod
    def from_element(cls, root: XmlNode | None) -> DocxNumbering:
        """Read a `w:numbering` element; None (a document without one) labels nothing."""
        numbering = cls()
        if root is None:
            return numbering
        abstract = {
            str(node.get(f"{W}abstractNumId")): _levels_from(node.iter(f"{W}lvl"))
            for node in root.iter(f"{W}abstractNum")
        }
        for num in root.iter(f"{W}num"):
            num_id = str(num.get(f"{W}numId"))
            ref = num.find(f"{W}abstractNumId")
            key = ref.get(f"{W}val") if ref is not None else None
            levels = dict(abstract.get(str(key), {}))
            numbering._abstract_of[num_id] = f"abstract:{key}" if key is not None else num_id
            for override in num.iter(f"{W}lvlOverride"):
                ilvl = _int(override.get(f"{W}ilvl"), 0)
                whole = override.find(f"{W}lvl")
                if whole is not None:
                    levels.update(_levels_from([whole]))
                start = override.find(f"{W}startOverride")
                if start is not None and ilvl in levels:
                    old = levels[ilvl]
                    levels[ilvl] = replace(old, start=_int(start.get(f"{W}val"), 1))
                    numbering._restarts.setdefault(num_id, []).append(ilvl)
            numbering._levels[num_id] = levels
        return numbering

    def ilvl_for_style(self, num_id: str, style_id: str) -> int | None:
        """The level a list links to a paragraph style (`w:pStyle`), None when it links none."""
        for ilvl, level in sorted(self._levels.get(num_id, {}).items()):
            if level.pstyle == style_id:
                return ilvl
        return None

    def label(self, num_id: str, ilvl: int) -> str:
        """The label Word shows for the next paragraph of this list level ("" when none)."""
        levels = self._levels.get(num_id, {})
        if ilvl not in levels:
            return ""
        counters = self._counters.setdefault(self._abstract_of.get(num_id, num_id), {})
        if num_id not in self._started:
            self._started.add(num_id)
            for restart in self._restarts.get(num_id, ()):
                for level in [k for k in counters if k >= restart]:
                    del counters[level]
        counters[ilvl] = counters.get(ilvl, levels[ilvl].start - 1) + 1
        for deeper in [k for k in counters if k > ilvl]:
            restart = levels[deeper].restart if deeper in levels else None
            if restart is None or (restart != 0 and ilvl + 1 <= restart):
                del counters[deeper]
        current = levels[ilvl]
        if current.fmt in ("bullet", "none") or not current.text:
            return ""

        def render(match: re.Match[str]) -> str:
            level = int(match.group(1)) - 1
            known = levels.get(level, _Level("decimal", "", 1, False))
            fmt = "decimal" if current.legal else known.fmt
            return format_number(fmt, counters.get(level, known.start))

        return re.sub(r"%(\d)", render, current.text).strip()


def num_pr(ppr: XmlNode | None) -> tuple[str | None, int | None]:
    """(numId, ilvl) a `w:pPr` sets itself; either is None when absent.

    A caller resolves a paragraph's numbering by asking its own pPr first, then its style
    chain's (following basedOn), and filling whichever is still None from the next one. A numId
    of "0" switches numbering off; `resolve` handles that.
    """
    numpr = ppr.find(f"{W}numPr") if ppr is not None else None
    if numpr is None:
        return None, None
    id_node, lvl_node = numpr.find(f"{W}numId"), numpr.find(f"{W}ilvl")
    num_id = str(id_node.get(f"{W}val")) if id_node is not None else None
    ilvl = _int(lvl_node.get(f"{W}val"), 0) if lvl_node is not None else None
    return num_id, ilvl


def resolve(
    chain: Iterable[XmlNode | None],
    numbering: DocxNumbering | None = None,
    style_id: str | None = None,
) -> tuple[str, int] | None:
    """The (numId, ilvl) of a paragraph from its pPr and then its styles' pPr, nearest first;
    None when the paragraph is not numbered (no numId, or numId 0). When nothing sets ilvl, the
    level the list links to the paragraph's style (`style_id`) is used, else 0."""
    num_id: str | None = None
    ilvl: int | None = None
    for ppr in chain:
        found_id, found_lvl = num_pr(ppr)
        num_id = num_id if num_id is not None else found_id
        ilvl = ilvl if ilvl is not None else found_lvl
        if num_id is not None and ilvl is not None:
            break
    if num_id is None or num_id == "0":
        return None
    if ilvl is None and numbering is not None and style_id is not None:
        ilvl = numbering.ilvl_for_style(num_id, style_id)
    return num_id, ilvl or 0
