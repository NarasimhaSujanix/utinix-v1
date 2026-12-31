"""The page notes the Adobe Scan app embeds in a PDF, told apart from any other embedded file.

The app stores one JSON file a page, `pageEntities.json`: what kind of page it took the picture
for, and whether it is a back side. Nothing here uses it and nothing opens it, but it is an
embedded file, and the intake gate refuses those: a program or an unread text could be inside.
So every scan made with the app was refused, 198 of 3,143 tender PDFs from one utility.

A name proves nothing, since anyone can call a file `pageEntities.json`. What is checked is all
of it: the dictionary of each embedded file is matched key by key against the ways it is
written in real files, and its data, at most `_MAX_NOTE_BYTES`, has to be JSON with those few
fields and values and nothing else. The app's entry has to point at an object checked so, and
that object may be written only once: a later one of the same number is what a reader would
open. One embedded file that is not such a note, and the PDF is refused as before. Bounded
reads of bytes only, like the rest of the gate.
"""

from __future__ import annotations

import json
import re
import zlib
from collections import Counter
from collections.abc import Iterable
from typing import Final, cast

_MAX_NOTE_BYTES: Final = 4096  # the largest of 1,131 real ones is 86
_W: Final = rb"[\x00\t\n\x0c\r ]{0,8}"
_NUMBER: Final = rb"\d{1,6}"
_NAME: Final = rb"\(pageEntities(?:\.|\\056)json\)"
_STRING: Final = rb"\((?:[^()\\/]|\\\d{3}){0,64}\)"  # a date; no `/`, so no key is read in it

FOREIGN_ENTRY: Final = (
    # The entry of one embedded file is a finding unless it is the app's, to its last key. The
    # look-behinds are why an entry with its keys in another order is one too.
    rb"(?!(?:"
    + rb"|".join(
        rb"(?<=/ADBE_Contact_Private" + gap + rb"/EF)"
        for gap in (rb"", rb" ", rb"\n", rb"\r\n", rb"\n  ")
    )
    + rb")"
    + _W + rb"<<" + _W + rb"/F" + _W + rb"\d{1,10} \d{1,5} R" + _W + rb">>"
    + _W + rb"/F" + _W + _NAME + _W + rb"/Type" + _W + rb"/Filespec"
    + _W + rb"/UF" + _W + _NAME + _W + rb">>)"
)  # fmt: skip
"""Regex source for what follows the name `/EF` where it is not the app's own entry."""

_APP_ENTRY: Final = re.compile(
    rb"/ADBE_Contact_Private[\n\r ]{0,4}/EF" + _W + rb"<<" + _W + rb"/F" + _W
    + rb"(\d{1,10}) \d{1,5} R"
)  # fmt: skip
_ANY_OBJECT: Final = re.compile(
    rb"(?<!\d)(\d{1,10})[\x00\t\n\x0c\r ]{1,8}\d{1,5}[\x00\t\n\x0c\r ]{1,8}obj"
)
# The header has to begin a line, so one written in a comment is not taken for the object's own.
_PDF_NOTE: Final = re.compile(
    rb"(?<![^\r\n])(?P<number>\d{1,10}) \d{1,5} obj" + _W + rb"<<(?P<keys>(?:" + _W + rb"(?:"
    rb"/(?:DL|Length)" + _W + _NUMBER
    + rb"|/Params" + _W + rb"<<(?:" + _W
    + rb"(?:/ModDate" + _W + _STRING + rb"|/Size" + _W + _NUMBER + rb")){1,2}" + _W + rb">>"
    rb"|/Subtype" + _W + rb"/application#2Fjson"
    rb"|/Type" + _W + rb"/EmbeddedFile"
    rb"|/Filter" + _W + rb"/FlateDecode"
    rb")){3,6})" + _W + rb">>" + _W + rb"stream(?:\r\n|\n)"
)  # fmt: skip
_PDF_NOTE_LENGTH: Final = re.compile(rb"/Length" + _W + rb"(\d{1,6})")
_PDF_NOTE_END: Final = re.compile(_W + rb"endstream")
_WORD: Final = re.compile(r"[A-Za-z][A-Za-z-]{0,19}")
_LANGUAGE: Final = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,2}")
_MAX_LANGUAGES: Final = 8
_FLAGS: Final = frozenset({"isBackSide", "usedOnDeviceOCR"})


def _is_word(value: object) -> bool:
    return isinstance(value, str) and _WORD.fullmatch(value) is not None


def _are_languages(value: object) -> bool:
    if not isinstance(value, list):
        return False
    tags = cast("list[object]", value)
    return len(tags) <= _MAX_LANGUAGES and all(
        isinstance(tag, str) and _LANGUAGE.fullmatch(tag) is not None for tag in tags
    )


def _no_repeats(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    return fields


def _is_note(data: bytes) -> bool:
    """Whether `data` is one note: the app's fields, each with the kind of value it writes."""
    try:
        fields = json.loads(data.decode("ascii"), object_pairs_hook=_no_repeats)
    except (ValueError, RecursionError):
        return False
    if not isinstance(fields, dict):
        return False
    note = cast("dict[str, object]", fields)
    languages = note.pop("languages", [])
    return (
        _is_word(note.pop("type", None))
        and _are_languages(languages)
        and _FLAGS.issuperset(note)
        and all(isinstance(value, bool) for value in note.values())
    )


def _inflated(data: bytes) -> bytes | None:
    """The whole of one small Flate stream; None when it is anything more or less."""
    inflater = zlib.decompressobj()
    try:
        plain = inflater.decompress(data, _MAX_NOTE_BYTES)
    except zlib.error:
        return None
    return plain if inflater.eof and not inflater.unused_data.strip() else None


def _holds_note(payload: bytes, header: re.Match[bytes]) -> bool:
    """Whether the stream that `header` begins is a note, read as its `/Length` has it."""
    keys = header["keys"]
    lengths = _PDF_NOTE_LENGTH.findall(keys)
    if len(lengths) != 1 or int(lengths[0]) > _MAX_NOTE_BYTES or keys.count(b"/Type") != 1:
        return False
    end = header.end() + int(lengths[0])
    if _PDF_NOTE_END.match(payload, end) is None:
        return False  # a reader that trusts `/Length` would get other bytes than these
    data = payload[header.end() : end]
    filters = keys.count(b"/Filter")
    plain = _inflated(data) if filters == 1 else data if filters == 0 else None
    return plain is not None and _is_note(plain)


def entry_targets(data: bytes) -> set[int]:
    """The numbers of the objects that the app's own entries in `data` point at."""
    return {int(entry[1]) for entry in _APP_ENTRY.finditer(data)}


def only_scan_notes(payload: bytes, embedded: re.Pattern[bytes], packed: Iterable[int]) -> bool:
    """Whether every place `payload` has the name `embedded` finds is one of the app's notes, and
    every entry of the app, those in object streams (`packed`) too, points at one of them."""
    held = [m for m in _PDF_NOTE.finditer(payload) if _holds_note(payload, m)]
    notes = [m.span() for m in held]
    numbers = {int(m["number"]) for m in held}
    if not numbers.issuperset(entry_targets(payload)) or not numbers.issuperset(packed):
        return False
    written = Counter(int(m[1]) for m in _ANY_OBJECT.finditer(payload))
    if any(written[number] != 1 for number in numbers):
        return False
    at = 0
    for name in embedded.finditer(payload):
        while at < len(notes) and notes[at][1] <= name.start():
            at += 1
        if at == len(notes) or name.start() < notes[at][0]:
            return False
    return bool(notes)
