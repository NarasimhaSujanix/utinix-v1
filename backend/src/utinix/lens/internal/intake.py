"""The intake gate: decide from the bytes whether a file may go to an extractor at all.

This is stages 1 and 2 of the pipeline (intake, type check) and it fails closed: a file is
admitted only when every check passes, and each refusal is a typed `IngestionError`. It follows
the OWASP File Upload Cheat Sheet. What each rule there maps to here:

==============================================  ==============================================
OWASP rule                                      Here
==============================================  ==============================================
List allowed extensions                         `IntakePolicy.allowed_media_types`; an extension
                                                outside the ones those types use is refused
Validate input before validating the extension  `check_filename` runs first, on decoded forms
Validate the type; do not trust Content-Type    magic bytes decide; the declared type can only
                                                add a refusal, never an admission
File signature validation                       signature, then the container's own parts
Filename safety, length limit                   `filename.py`; the stored name is generated
Set a file size limit                           `max_bytes`, checked before anything is read
Limits after decompression (ZIP bombs)          entry count, declared size and ratio caps, read
                                                from the directory before any part is inflated
ZIP files are not recommended                   every archive is `archive_not_supported`
Macros, hidden scripts                          VBA projects, XLM macro sheets, ActiveX, remote
                                                templates
PDF JavaScript, launch actions, embedded files  refused (`macros_present`) with a named detail;
                                                XFA forms too. The page notes of the Adobe Scan
                                                app are the one embedded file let through
Images: resource limits                         pixel cap read from the header, nothing decoded
==============================================  ==============================================

The remaining rules belong to other layers and are not repeated here: authentication and
authorisation (Keystone, the API), CSRF (the BFF session), storage outside the web root and
download by id (Vault's object store), antivirus (Vault's scan worker, whose verdict the
pipeline waits for) and content disarm for files served back to people (not built: see
`docs/lens/two-lane-ingestion.md`).

**This module never parses a file.** It runs in the worker, which holds database and model
credentials, and a parser bug there is the breach the sandbox exists to prevent. Everything
here is a bounded read of bytes: signatures, a ZIP's central directory, a few small XML parts
inflated under a cap, a PDF's names. Page counts, which need a real parser, are enforced after
extraction by `check_page_limit`.

Reading names without parsing has a known edge, and it is stated here so nobody takes the gate
for more than it is. Where a check cannot tell what a reader would see, it refuses
(`pdf_unscannable`, `ooxml_declaration_unreadable`) or looks at more bytes, never fewer. That
holds for files that are valid syntax. Three things are still open:

- A reader that forgives broken syntax can be shown an object stream this gate does not see.
  One that skips stray tokens inside a dictionary reads `/N` and `/First` on either side of
  the text of an object header as one dictionary; this gate reads two, and neither is an
  object stream. Closing that needs the parser, and the parser runs in the sandbox.
- In a PDF with `/Encrypt`, under a profile that admits one (Knowledge), an object stream that
  does not inflate is taken for ciphertext and passed over. Those that do inflate are searched
  like any other, so only claiming to be encrypted hides nothing in a plain Flate stream.
- Names are matched as bytes, not as a reader would after parsing strings. A title such as
  `(HTML/JavaScript basics)` or `(see CSS/JS (minified))` is refused as `pdf_javascript`.

Nothing here logs, and no failure carries a filename or a byte of content (I-1).
"""

from __future__ import annotations

import hashlib
import lzma
import re
import struct
import zipfile
import zlib
from bisect import bisect_left
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from io import BytesIO
from typing import Final
from urllib.parse import unquote

from utinix.lens.internal.detect import (
    DOCX_MEDIA_TYPE,
    OLE_MEDIA_TYPE,
    OPC_PACKAGE_MEDIA_TYPE,
    PDF_MEDIA_TYPE,
    PPTX_MEDIA_TYPE,
    UNKNOWN_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
    ZIP_READ_ERRORS,
    detect_type,
    is_encrypted_office,
    looks_textual,
    refine_container,
    zip_infos,
    zip_read_failure,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.filename import CheckedName, check_filename
from utinix.lens.internal.pdf_notes import FOREIGN_ENTRY, entry_targets, only_scan_notes

_MIB: Final = 1024 * 1024

PNG_MEDIA_TYPE: Final = "image/png"
JPEG_MEDIA_TYPE: Final = "image/jpeg"
OOXML_MEDIA_TYPES: Final = frozenset({DOCX_MEDIA_TYPE, PPTX_MEDIA_TYPE, XLSX_MEDIA_TYPE})
IMAGE_MEDIA_TYPES: Final = frozenset({PNG_MEDIA_TYPE, JPEG_MEDIA_TYPE})

# The extensions that agree with each media type. A file whose bytes are one type and whose
# name ends in another type's extension is `type_mismatch`, even when both types are allowed:
# whatever reads the name later (a browser, a desktop, a person) would be told the wrong thing.
EXTENSIONS: Final[dict[str, frozenset[str]]] = {
    PDF_MEDIA_TYPE: frozenset({".pdf"}),
    DOCX_MEDIA_TYPE: frozenset({".docx"}),
    PPTX_MEDIA_TYPE: frozenset({".pptx"}),
    XLSX_MEDIA_TYPE: frozenset({".xlsx"}),
    "text/plain": frozenset({".txt", ".text"}),
    "text/markdown": frozenset({".md", ".markdown"}),
    "text/html": frozenset({".html", ".htm"}),
    "text/csv": frozenset({".csv"}),
    "text/tab-separated-values": frozenset({".tsv"}),
    "application/json": frozenset({".json"}),
    "application/xml": frozenset({".xml"}),
    PNG_MEDIA_TYPE: frozenset({".png"}),
    JPEG_MEDIA_TYPE: frozenset({".jpg", ".jpeg"}),
}
# Text formats carry no signature, so among them the extension names the format. It can only
# choose between text types: bytes that are not text are never made text by a name.
_TEXT_TYPES: Final = frozenset(
    {
        "text/plain",
        "text/markdown",
        "text/html",
        "text/csv",
        "text/tab-separated-values",
        "application/json",
        "application/xml",
    }
)
_TEXT_BY_EXTENSION: Final = {
    extension: media_type
    for media_type in sorted(_TEXT_TYPES)
    for extension in EXTENSIONS[media_type]
}

# What a client may say a file is, folded to the family the bytes are compared with. A declared
# type that is not here (`application/octet-stream`, the `application/vnd.ms-excel` Windows
# sends for a CSV) proves nothing either way and is ignored: the header is a courtesy check for
# an honest mistake, never evidence (OWASP: "don't trust the Content-Type header").
_TEXT_FAMILY: Final = "text"
_DECLARED_FAMILY: Final[dict[str, str]] = {
    "application/pdf": PDF_MEDIA_TYPE,
    "application/x-pdf": PDF_MEDIA_TYPE,
    DOCX_MEDIA_TYPE: DOCX_MEDIA_TYPE,
    PPTX_MEDIA_TYPE: PPTX_MEDIA_TYPE,
    XLSX_MEDIA_TYPE: XLSX_MEDIA_TYPE,
    "image/png": PNG_MEDIA_TYPE,
    "image/jpeg": JPEG_MEDIA_TYPE,
    "image/jpg": JPEG_MEDIA_TYPE,
    "image/pjpeg": JPEG_MEDIA_TYPE,
    **dict.fromkeys(_TEXT_TYPES, _TEXT_FAMILY),
    "text/xml": _TEXT_FAMILY,
    "text/json": _TEXT_FAMILY,
    "text/x-markdown": _TEXT_FAMILY,
    "application/csv": _TEXT_FAMILY,
}

# Signatures refused by name, so the reason says what the file is. Each is anchored at the
# offset given; none can occur at that offset in a type the gate admits.
_EXECUTABLE_SIGNATURES: Final[tuple[tuple[int, bytes], ...]] = (
    (0, b"\x7fELF"),
    (0, b"\xfe\xed\xfa\xce"),  # Mach-O, both widths and byte orders
    (0, b"\xfe\xed\xfa\xcf"),
    (0, b"\xce\xfa\xed\xfe"),
    (0, b"\xcf\xfa\xed\xfe"),
    (0, b"\xca\xfe\xba\xbe"),  # Java class, Mach-O universal
    (0, b"\x00asm"),  # WebAssembly
    (0, b"dex\n"),  # Android
)
# Signatures made only of letters also start honest prose ("MZ" is a set of initials), so they
# count only when the bytes after them are binary: a real header holds a NUL or a low control
# byte within its first 64 bytes, and text never does.
_ASCII_EXECUTABLE_SIGNATURES: Final = (b"MZ",)  # Windows PE and DLL, and DOS
_ASCII_ARCHIVE_SIGNATURES: Final = (b"LZIP", b"MSCF", b"xar!")  # lzip, cabinet, xar
_BINARY_HEAD_BYTES: Final = 64
_LOWEST_TEXT_BYTE: Final = 0x09  # TAB; anything below it is never in a text file
# A script names its interpreter on the first line: `#!/bin/sh`, `#! /usr/bin/env python`.
_SHEBANG: Final = re.compile(rb"#![ \t]*/")
_ARCHIVE_SIGNATURES: Final[tuple[tuple[int, bytes], ...]] = (
    (0, b"\x1f\x8b"),  # gzip
    (0, b"BZh"),
    (0, b"\xfd7zXZ\x00"),
    (0, b"7z\xbc\xaf\x27\x1c"),
    (0, b"Rar!\x1a\x07"),
    (0, b"\x28\xb5\x2f\xfd"),  # zstd
    (257, b"ustar"),  # tar
    (0x8001, b"CD001"),  # ISO 9660
)
_ARCHIVE_MEDIA_TYPES: Final = frozenset(
    {"application/zip", "application/gzip", "application/x-bzip2"}
)

_UTF32_BOMS: Final = (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")
_UTF16_BOMS: Final = (b"\xff\xfe", b"\xfe\xff")
# How much of a text file is checked for being text. The routing sniff reads 1 KiB; the gate
# reads far more, so a binary tail behind a prose preamble is refused here.
_TEXT_WINDOW: Final = _MIB
_SNIFF_BYTES: Final = 1024
_ISO_SNIFF_BYTES: Final = 0x8001 + 5

# ---------------------------------------------------------------------------------- OOXML
# A declaration part is usually a few kilobytes, but a relationships part grows with the
# document: eight thousand hyperlinks make 1.5 MiB of it. Nothing here inflates more than this
# from any one part, or from all of them together, whatever the directory claims.
_MAX_PART_READ: Final = 16 * _MIB
_MAX_DECLARATION_BYTES: Final = 64 * _MIB
_MAX_DECLARATION_PARTS: Final = 2_000
_CONTENT_TYPES: Final = "[content_types].xml"  # compared case-folded, as Office reads part names
_ZIP_ENCRYPTED_FLAG: Final = 0x1
# What `zipfile` raises on a part it cannot give back, besides the errors `detect` names: a
# bad offset (`ValueError`), a truncated part, and a broken bzip2 or LZMA stream.
_PART_READ_ERRORS: Final = (zipfile.BadZipFile, EOFError, ValueError, OSError, lzma.LZMAError)
# `detect` types a package by these parts. They are repeated here for one check only: a main
# part stored with a backslash, which `zipfile` reads as this name on Windows and not on Linux.
_MAIN_PARTS: Final = frozenset({"word/document.xml", "ppt/presentation.xml", "xl/workbook.xml"})
# How an XML reader picks a part's encoding before it can read the declaration (XML 1.0,
# appendix F): a byte-order mark, or the shape of `<` in the first bytes. Longest first, since
# a UTF-32 mark starts with a UTF-16 one. Everything else is read byte for byte (Latin-1):
# what is matched is ASCII, and ASCII is the same bytes in UTF-8 and in every code page.
_XML_ENCODINGS: Final[tuple[tuple[bytes, str], ...]] = (
    (b"\xff\xfe\x00\x00", "utf-32"),
    (b"\x00\x00\xfe\xff", "utf-32"),
    (b"<\x00\x00\x00", "utf-32-le"),
    (b"\x00\x00\x00<", "utf-32-be"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
    (b"<\x00", "utf-16-le"),
    (b"\x00<", "utf-16-be"),
)
_UTF8_BOM: Final = "\xef\xbb\xbf"  # as it reads in Latin-1
_XML_SPACE: Final = " \t\r\n"
_XML_DECLARED_ENCODING: Final = re.compile(r"encoding\s*=\s*[\"']([^\"']*)[\"']", re.IGNORECASE)
# Declared encodings in which ASCII is written as ASCII, so the byte-for-byte reading is right.
# UTF-7 and EBCDIC are not: `+AHY-baProject` is `vbaProject` to a reader that honours them.
_ASCII_ENCODINGS: Final = frozenset(
    {"utf8", "utf16", "utf16le", "utf16be", "utf32", "utf32le", "utf32be", "usascii", "ascii"}
)
_ASCII_ENCODING_FAMILIES: Final = ("iso8859", "windows125", "cp125", "latin")
# `&#97;` and `&#x61;` are both `a`, with any number of leading zeros. `html.unescape` is not
# used: it raises on a reference with more than 4,300 digits, and it resolves HTML names that
# XML does not have. The five XML names (`&amp;` and so on) spell nothing that is matched here.
_CHARACTER_REFERENCE: Final = re.compile(r"&#(?:[xX]0*([0-9a-fA-F]{1,6})|0*([0-9]{1,7}));")
_MAX_CODE_POINT: Final = 0x10FFFF
_MACRO_MARKERS: Final = (
    "vnd.ms-office.vbaproject",  # the VBA project part's content type
    "/relationships/vbaproject",  # the relationship that points at it
    "macroenabled",  # a macro-enabled main part: .docm, .xlsm, .pptm and their templates
)
_ACTIVEX_MARKERS: Final = ("vnd.ms-office.activex", "/relationships/control")
# Excel 4.0 (XLM) macro sheets and the dialog sheets that go with them: formulas that run with
# no VBA project anywhere in the package.
_XLM_MARKERS: Final = (
    "vnd.ms-excel.macrosheet",
    "vnd.ms-excel.intlmacrosheet",
    "spreadsheetml.dialogsheet",
    "/relationships/xlmacrosheet",
    "/relationships/xlintlmacrosheet",
    "/relationships/dialogsheet",
)
_XLM_FOLDERS: Final = ("xl/macrosheets/", "xl/dialogsheets/")
# One `Relationship` start tag, with any namespace prefix: from its `<` to the next `<`. A
# well-formed attribute value cannot hold a raw `<`, so the whole tag is inside that span
# whatever its length and whatever `>` or quotes its values contain.
_RELATIONSHIP: Final = re.compile(
    r"<(?:[^\s<>/:=\"']*+:)?relationship(?![\w.:\-])([^<]*)", re.IGNORECASE
)
# The attributes are read one after another from the element name, as an XML reader reads
# them, so a quote inside one value cannot open another (`Id="a Target='"` once swallowed the
# real `Target`). Nothing here gives back what it has matched, so the cost is linear.
_ATTRIBUTE: Final = re.compile(r"\s++([^\s=<>\"'/]++)\s*+=\s*+(?:\"([^\"]*+)\"|'([^']*+)')")
_TAG_END: Final = re.compile(r"\s*+/?>")
# A relationship of one of these kinds that points outside the machine makes Office fetch and
# act on a remote file when the document opens (template injection is how a macro-free DOCX
# delivers a macro). An external hyperlink or image is ordinary and is not in this list.
_REMOTE_KINDS: Final = ("/attachedtemplate", "/oleobject", "/frame", "/subdocument")
_URL_SCHEME: Final = re.compile(r"([a-z][a-z0-9+.\-]*):")
_DRIVE_HOST: Final = re.compile(r"[a-z][:|]")
_LOCAL_HOSTS: Final = frozenset({"", "localhost"})
# Control characters are dropped from a target before it is read, as URL parsers drop them.
_CONTROL_CHARACTERS: Final = dict.fromkeys([*range(0x20), 0x7F])
_WINDOWS_DRIVE: Final = re.compile(r"^[A-Za-z]:")

# ------------------------------------------------------------------------------------ PDF
_PDF_WHITE: Final = rb"[\x00\t\n\x0c\r ]"
_PDF_REGULAR: Final = rb"[^\x00\t\n\x0c\r ()<>\[\]{}/%]"  # a byte that continues a name
# Every pattern used on a PDF has bounded quantifiers only, so its cost per byte is a constant
# whatever the bytes are (`\d+\s+\d+\s+obj` was quadratic on a long run of digits).
#
# An object header, `12 0 obj`, ending where the search window ends. One written more loosely
# than this is not seen, and then the text before it stays part of the dictionary searched:
# missing a header widens what is read, it never narrows it.
_PDF_OBJ: Final = re.compile(
    rb"(?<!\d)\d{1,10}[\x00\t\n\x0c\r ]{1,8}\d{1,5}[\x00\t\n\x0c\r ]{1,8}obj\Z"
)
_PDF_OBJ_REACH: Final = 10 + 8 + 5 + 8  # the longest header, less its `obj`
# The two words the object-stream pass stops at. The plain alternation is what keeps the pass
# fast over megabytes of image data; whether an `obj` is a header is settled afterwards.
_PDF_KEYWORD: Final = re.compile(rb"obj(?!" + _PDF_REGULAR + rb")|stream")
_PDF_STREAM: Final = re.compile(rb"(?<!end)stream(?:\r\n|\n|\r)")
_PDF_STRING_MARK: Final = re.compile(rb"[()\\]")
_PDF_ENCRYPT: Final = b"Encrypt"
# What makes a stream an object stream. `/Type /ObjStm` is optional to a reader, which finds
# the stream through the cross-reference table; `/N` and `/First` it cannot do without.
_PDF_OBJECT_STREAM: Final = b"ObjStm"
_PDF_OBJECT_STREAM_KEYS: Final = (b"N", b"First")
# Keys that change how the data is decoded: parameters (a predictor), and the abbreviations
# and external-file keys some readers take in their place. With any of them the bytes inflated
# here are not the bytes the reader gets.
_PDF_UNREADABLE_KEYS: Final = (b"DecodeParms", b"DP", b"F", b"FFilter", b"FDecodeParms")
_PDF_FILTER: Final = b"Filter"
# The one filter read here: `/Filter /FlateDecode` or `/Filter [/FlateDecode]`, written directly.
_PDF_FLATE_FILTER: Final = re.compile(
    rb"/Filter[\x00\t\n\x0c\r ]{0,64}(?:/(?:FlateDecode|Fl)"
    rb"|\[[\x00\t\n\x0c\r ]{0,64}/(?:FlateDecode|Fl)[\x00\t\n\x0c\r ]{0,64}\])"
    rb"(?![^\x00\t\n\x0c\r ()<>\[\]{}/%])"
)
_EMBEDDED: Final = b"EmbeddedFile"
# Checked in this order; the first found names the refusal.
_PDF_ACTIVE_NAMES: Final[tuple[tuple[bytes, str], ...]] = (
    (b"JavaScript", "pdf_javascript"),
    (b"JS", "pdf_javascript"),
    (b"XFA", "pdf_xfa"),
    (b"Launch", "pdf_launch_action"),
    (_EMBEDDED, "pdf_embedded_file"),
    (b"EmbeddedFiles", "pdf_embedded_file"),
    (b"RichMedia", "pdf_rich_media"),
    (b"Rendition", "pdf_rich_media"),
)
# The entry of an embedded file that is not the Adobe Scan app's page note (`pdf_notes`). It
# refuses nothing alone: it only takes away the exception made for a PDF whose every embedded
# file is such a note. `/RF` lists more files beside the entry's own; the app writes none.
_PDF_FOREIGN_ENTRY: Final = b"EF"
_PDF_RELATED_FILES: Final = b"RF"
_PDF_FOREIGN: Final = (_PDF_FOREIGN_ENTRY, _PDF_RELATED_FILES)
_PDF_NAMES: Final = (*(name for name, _ in _PDF_ACTIVE_NAMES), *_PDF_FOREIGN)
# `/JS` is three bytes. In 50 MiB of compressed image data three given bytes followed by a
# delimiter turn up by chance about once in five files, so it is looked for only where objects
# are written: outside stream data, and inside decoded object streams. The other names cannot
# occur by chance and are looked for everywhere, which also covers a file built to hide its
# objects behind a fake `stream` keyword: every JavaScript action carries `/S /JavaScript`
# beside its `/JS`. `/EF` and `/RF` are as short but have no such companion, so before the
# exception is made they are looked for everywhere, with the value a real one has. A comment
# between the name and the value is read to its end there (`_PDF_COMMENTS`).
_PDF_NARROW_NAMES: Final = (b"JS", *_PDF_FOREIGN)
_PDF_WIDE_NAMES: Final = tuple(name for name in _PDF_NAMES if name not in _PDF_NARROW_NAMES)


def _name_source(name: bytes) -> bytes:
    """Regex source for the PDF name `name` after its `/`, whole, plain or with `#xx` escapes.

    Any byte of a name may be written as `#` and two hex digits: `/J#61vaScript` is
    `/JavaScript` (ISO 32000-1, 7.3.5). The source has no quantifier at all, so a search costs
    the same per byte whatever the bytes are, and a miss costs no Python work.
    """
    units: list[str] = []
    for byte in name:
        digits = "".join(
            f"[{digit}{digit.upper()}]" if digit.isalpha() else digit for digit in f"{byte:02x}"
        )
        units.append(f"(?:{re.escape(chr(byte))}|#{digits})")
    return "".join(units).encode("ascii") + b"(?!" + _PDF_REGULAR + b")"


def _any_name(sources: dict[bytes, bytes]) -> re.Pattern[bytes]:
    """One pattern for any of the names in `sources`, each with its regex source.

    The look at the first byte is what makes the pass cheap: most names in a file fail it
    without any of the alternatives being tried.
    """
    first = bytes(sorted({name[0] for name in sources}))
    return re.compile(b"/(?=[#" + first + b"])(?:" + b"|".join(sources.values()) + b")")


def _after_gap(value: bytes) -> bytes:
    """Regex source for white space and then `value`, or then something that hides the value.

    More white space than is followed, a comment and the end of the data all count as the
    value being there: what cannot be read as far as the value is taken to have one.
    """
    return _PDF_WHITE + rb"{0,64}+(?:" + _PDF_WHITE + rb"|%|\Z|" + value + rb")"


_PDF_NAME: Final = {
    name: re.compile(b"/" + _name_source(name))
    for name in (_PDF_ENCRYPT, _PDF_FILTER, _PDF_OBJECT_STREAM, *_PDF_OBJECT_STREAM_KEYS)
}
_PDF_UNREADABLE: Final = _any_name({key: _name_source(key) for key in _PDF_UNREADABLE_KEYS})
# Names are matched as bytes, with no notion of being inside a literal string: tracking
# strings would mean a second reading of the file that can disagree with the reader's, and
# every disagreement is a way in. Two narrow rules stand in for it. A short name counts only
# when a value follows it: `/JS (code)`, `/JS <hex>`, `/JS 9 0 R`, `/XFA [` or `/XFA 9 0 R`.
# So the `/JS/` in a URI is not a finding. And `/JavaScript` directly before `)` is the end of
# a string (`(Intro to HTML/JavaScript)`), never a key or a value in a dictionary.
#
# Each rule is part of the name's own pattern, so a name that is not active content is passed
# over without leaving the regex engine: an object stream may inflate to a quarter of a
# gigabyte of `/JS/`. The value is looked for about 260 bytes deep (`_after_gap`, and the
# digits of a reference); a number with more digits than are read counts as a value too.
_PDF_NUMBER: Final = rb"\d{1,32}+"


def _reference(after: Callable[[bytes], bytes]) -> bytes:
    """Regex source for a reference, `9 0 R`, with each gap in it read the way `after` does."""
    generation = _PDF_NUMBER + rb"(?:\d|" + after(rb"R") + rb")"
    return _PDF_NUMBER + rb"(?:\d|" + after(generation) + rb")"


_PDF_REFERENCE: Final = _reference(_after_gap)
_PDF_VALUE_AFTER: Final = {
    b"JS": rb"(?=" + _after_gap(rb"[(<]|" + _PDF_REFERENCE) + rb")",
    b"XFA": rb"(?=" + _after_gap(rb"\[|" + _PDF_REFERENCE) + rb")",
    b"JavaScript": rb"(?!\))",
    _PDF_FOREIGN_ENTRY: FOREIGN_ENTRY,
    _PDF_RELATED_FILES: rb"(?=" + _after_gap(rb"<<|" + _PDF_REFERENCE) + rb")",
}
_PDF_ACTIVE_SOURCE: Final = {
    name: _name_source(name) + _PDF_VALUE_AFTER.get(name, b"") for name in _PDF_NAMES
}
_PDF_ACTIVE: Final = {
    name: re.compile(b"/" + source) for name, source in _PDF_ACTIVE_SOURCE.items()
}
# The search of the whole file for `/EF` and `/RF` reads picture data too, and in compressed
# data the four bytes `/EF%` turn up by chance: one real scan in 198 was refused for them. A
# comment is white space to a reader and ends with its line, at CR or LF (ISO 32000-1, 7.2.3),
# so this one search reads each comment to its end and looks for the value after it. Whatever
# is not read that far still counts as the value being there: a comment longer than
# `_PDF_COMMENT_REACH`, more comments than `_PDF_COMMENTS_READ`, a comment the data ends in,
# and two more.
#
# A comment that holds `/EF` or `/RF` again. That keeps the search linear: no name is ever
# inside the bytes read for another. With the bounds alone, 4 MiB of `/EF%` took 24 s.
#
# A form feed in a comment, when `<`, a digit, `R` or more white space than is followed comes
# after it. A reader built on a PostScript scanner ends a comment at a form feed too (PLRM
# 3.2.2), and to that reader those bytes may be the value.
#
# The other searches keep `_after_gap` as it is: they read object text, where the chance does
# not arise, and the pieces of an object stream overlap by less than a comment may run.
_PDF_COMMENT_REACH: Final = 4096  # random bytes go this far with no line end once in 1e14 times
_PDF_COMMENTS_READ: Final = 8
_PDF_COMMENTS: Final = (
    rb"(?:" + _PDF_WHITE + rb"{0,64}+%(?:[^\n\x0c\r/]"
    rb"|\x0c[\x00\t\x0c ]{0,64}+(?![\x00\t\x0c <\dR])"
    rb"|/(?!" + b"|".join(_name_source(name) for name in _PDF_FOREIGN) + rb")"
    rb"){0,%d}+[\n\r]){0,%d}+" % (_PDF_COMMENT_REACH, _PDF_COMMENTS_READ)
)


def _after_comments(value: bytes) -> bytes:
    """Regex source for `_after_gap`, with the comments before `value` read to their end."""
    return _PDF_COMMENTS + _after_gap(value)


_PDF_FOREIGN_VALUE: Final = rb"(?=" + _after_comments(rb"<<|" + _reference(_after_comments)) + rb")"
_PDF_ANY_FOREIGN: Final = re.compile(
    b"/" + _name_source(_PDF_FOREIGN_ENTRY) + _PDF_FOREIGN_VALUE + FOREIGN_ENTRY
    + b"|/" + _name_source(_PDF_RELATED_FILES) + _PDF_FOREIGN_VALUE
)  # fmt: skip
# Any of them, in one pass: nearly every file has none, and is done after this search.
_PDF_ANY_ACTIVE: Final = _any_name(_PDF_ACTIVE_SOURCE)
# Object streams are inflated a piece at a time, and each piece is searched with this much of
# the one before it, so a name and the value after it (300 bytes at most) are seen whole.
_PDF_PIECE: Final = _MIB
_PDF_FIRST_PIECE: Final = 256
_PDF_OVERLAP: Final = 1024
_PDF_MAX_DICTIONARY: Final = _MIB  # an object stream's dictionary is a few hundred bytes
# A tagged PDF of a few thousand pages has tens of thousands of object streams and inflates to
# tens of megabytes; these are far above that, and a bomb stops here. Memory does not grow
# with either: one piece of one stream is held at a time.
_PDF_MAX_OBJECT_STREAMS: Final = 200_000
_PDF_MAX_INFLATED: Final = 256 * _MIB  # all object streams together
_PDF_MAX_STRING_MARKS: Final = 2_000_000  # parentheses followed in stream dictionaries

# ---------------------------------------------------------------------------------- images
_PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
_JPEG_MAX_SEGMENTS: Final = 4_096
# Start-of-frame markers, which carry the size: C0-CF without C4 (Huffman tables), C8
# (reserved) and CC (arithmetic conditioning).
_JPEG_SOF: Final = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


@dataclass(frozen=True, slots=True)
class IntakePolicy:
    """What one profile admits. Frozen: a deployment builds its own with `dataclasses.replace`.

    `allowed_media_types` is the allowlist, and deliberately lists media types and not
    extensions: the extensions follow from it (`EXTENSIONS`), so the two cannot disagree.
    """

    allowed_media_types: frozenset[str]
    # None is "no size limit" (the Knowledge lane, for now). The archive, ratio and pixel caps
    # below are not size limits but bomb guards, and have no "off": they bound what a small
    # file may expand to, which a byte cap on the file itself says nothing about.
    max_bytes: int | None
    max_pages: int | None = None
    require_filename: bool = False
    # An owner password alone (printing or copying restricted, no password to open) still puts
    # `/Encrypt` in the file. Chat refuses it like Shield's upload scan does; Knowledge leaves
    # the decision to the extractor, which refuses only a PDF it cannot open.
    refuse_pdf_encryption: bool = True
    refuse_active_content: bool = True
    max_archive_entries: int = 5_000
    max_unpacked_bytes: int = 512 * _MIB
    # Deflate tops out near 1032:1; real Office files sit between 2:1 and about 40:1. The ratio
    # is enforced only above `ratio_floor_bytes` unpacked, because a tiny, repetitive sheet
    # compresses very well and expands to nothing that matters.
    max_compression_ratio: int = 100
    ratio_floor_bytes: int = 32 * _MIB
    max_image_pixels: int = 80_000_000

    def __post_init__(self) -> None:
        unknown = self.allowed_media_types - EXTENSIONS.keys()
        if unknown:
            msg = "intake policy: a media type with no known extensions is allowed"
            raise ValueError(msg)
        positive = (
            1 if self.max_bytes is None else self.max_bytes,
            self.max_archive_entries,
            self.max_unpacked_bytes,
            self.max_compression_ratio,
            self.max_image_pixels,
        )
        if min(positive) < 1 or self.ratio_floor_bytes < 0:
            raise ValueError("intake policy: limits must be positive")
        if self.max_pages is not None and self.max_pages < 1:
            raise ValueError("intake policy: max_pages must be positive or None")

    @property
    def allowed_extensions(self) -> frozenset[str]:
        """Every extension some allowed type uses."""
        return frozenset(
            extension
            for media_type in self.allowed_media_types
            for extension in EXTENSIONS[media_type]
        )


@dataclass(frozen=True, slots=True)
class IntakeReport:
    """What the gate established about an admitted file. Facts and a hash, never content."""

    media_type: str
    size_bytes: int
    sha256: str
    extension: str
    name: CheckedName | None
    image_size: tuple[int, int] | None = None


def _starts(payload: bytes, signatures: tuple[tuple[int, bytes], ...]) -> bool:
    return any(payload.startswith(signature, offset) for offset, signature in signatures)


def _binary_head(payload: bytes) -> bool:
    return any(byte < _LOWEST_TEXT_BYTE for byte in payload[:_BINARY_HEAD_BYTES])


def _is_executable(payload: bytes) -> bool:
    return (
        _starts(payload, _EXECUTABLE_SIGNATURES)
        or _SHEBANG.match(payload) is not None
        or (payload.startswith(_ASCII_EXECUTABLE_SIGNATURES) and _binary_head(payload))
    )


def _is_archive(payload: bytes) -> bool:
    return _starts(payload[:_ISO_SNIFF_BYTES], _ARCHIVE_SIGNATURES) or (
        payload.startswith(_ASCII_ARCHIVE_SIGNATURES) and _binary_head(payload)
    )


def _bom_text(payload: bytes) -> bool:
    """True for UTF-16 or UTF-32 text with a byte-order mark, which the text extractor reads.

    Such a file is full of NUL bytes, so the UTF-8 sniff rightly calls it binary; the mark makes
    it unambiguous, and the window is decoded exactly as the extractor will decode the file.
    """
    if payload.startswith(_UTF32_BOMS):
        encoding, unit = "utf-32", 4
    elif payload.startswith(_UTF16_BOMS):
        encoding, unit = "utf-16", 2
    else:
        return False
    window = payload[: _TEXT_WINDOW - _TEXT_WINDOW % unit]
    try:
        text = window.decode(encoding, errors="strict")
    except UnicodeDecodeError:
        # A surrogate pair cut by the window is not evidence against the file.
        try:
            text = window[:-unit].decode(encoding, errors="strict")
        except UnicodeDecodeError:
            return False
    return bool(text) and looks_textual(text.encode("utf-8"))


def _sniff(payload: bytes) -> str:
    """The media type the bytes themselves show; the filename plays no part.

    Refuses, by name, what the gate never admits: executables and every archive.
    """
    if _is_executable(payload):
        raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "executable")
    if _is_archive(payload):
        raise IngestionError(FailureReason.ARCHIVE_NOT_SUPPORTED, "archive")
    if _bom_text(payload):
        return "text/plain"
    detected = detect_type(payload[:_SNIFF_BYTES], None)
    if detected.source == "content" and not looks_textual(payload[:_TEXT_WINDOW]):
        # The first kilobyte read as text and the megabyte after it did not.
        raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "unrecognised_content")
    media_type = refine_container(payload, detected).media_type
    if detected.media_type == "application/zip" and _backslashed_main_part(payload):
        raise IngestionError(FailureReason.CORRUPT, "zip_unsafe_member_name")
    if media_type == OPC_PACKAGE_MEDIA_TYPE:
        raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "ooxml_variant")
    if media_type == OLE_MEDIA_TYPE:
        if is_encrypted_office(payload):
            raise IngestionError(FailureReason.ENCRYPTED, "office_encrypted")
        raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "legacy_office")
    if media_type in _ARCHIVE_MEDIA_TYPES:
        raise IngestionError(FailureReason.ARCHIVE_NOT_SUPPORTED, "archive")
    if media_type == UNKNOWN_MEDIA_TYPE:
        raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "unrecognised_content")
    return media_type


def _agree(sniffed: str, extension: str) -> str:
    """The file's type once the name is taken into account, or `type_mismatch`.

    A signature fixes the type and the extension must be one of that type's. Text has no
    signature, so there the extension picks which text format it is, and nothing else.
    """
    if sniffed == "text/plain":
        if not extension:
            return sniffed
        named = _TEXT_BY_EXTENSION.get(extension)
        if named is None:
            raise IngestionError(FailureReason.TYPE_MISMATCH, "text_with_binary_extension")
        return named
    if extension and extension not in EXTENSIONS.get(sniffed, frozenset()):
        raise IngestionError(FailureReason.TYPE_MISMATCH, "extension_mismatch")
    return sniffed


def _check_declared(declared: str | None, media_type: str) -> None:
    """Refuse a declared content type that names a different kind of file than the bytes are."""
    if not declared:
        return
    family = _DECLARED_FAMILY.get(declared.split(";", 1)[0].strip().lower())
    if family is None:
        return
    actual = _TEXT_FAMILY if media_type in _TEXT_TYPES else media_type
    if family != actual:
        raise IngestionError(FailureReason.TYPE_MISMATCH, "declared_type_mismatch")


# ---------------------------------------------------------------------------------- OOXML


def _unsafe_member(name: str) -> bool:
    """A part name no Office file has: absolute, with a drive, a backslash, or climbing out.

    Given the name as the archive stores it (`ZipInfo.orig_filename`). The name `zipfile`
    reports is cut at a NUL everywhere and has its backslashes turned to slashes on Windows
    only, so it would hide both, and the second on one platform and not the other.
    """
    return (
        not name
        or "\x00" in name
        or "\\" in name
        or name.startswith("/")
        or _WINDOWS_DRIVE.match(name) is not None
        or ".." in name.split("/")
    )


def _backslashed_main_part(payload: bytes) -> bool:
    """Whether a main part is stored with a backslash in its name: `word\\document.xml`.

    Windows reads that as the main part and Linux does not, so the same bytes would be a DOCX
    on one and an unknown package on the other. It is refused, the same way, on both.
    """
    infos = zip_infos(payload)
    return infos is not None and any(
        "\\" in info.orig_filename and info.orig_filename.replace("\\", "/") in _MAIN_PARTS
        for info in infos
    )


def _check_package_size(infos: list[zipfile.ZipInfo], packed: int, policy: IntakePolicy) -> None:
    """The directory's own claims against the caps, before one byte is inflated.

    A directory can lie about sizes, but only in the attacker's disfavour: every later read
    goes through stdlib `zipfile`, which stops at the declared size and checks the CRC, so
    under-declaring raises there and over-declaring is refused here. A part that claims more
    compressed bytes than it has runs into its neighbour, and `zipfile` will not open it.

    The ratio is held by the package and by each part. Over the package alone, a few megabytes
    of stored padding would hide one part that expands a thousand times.
    """
    if len(infos) > policy.max_archive_entries:
        raise IngestionError(FailureReason.TOO_LARGE, "zip_entry_cap")
    unpacked = sum(info.file_size for info in infos)
    if unpacked > policy.max_unpacked_bytes:
        raise IngestionError(FailureReason.TOO_LARGE, "zip_unpacked_cap")
    sizes = [(unpacked, packed), *((info.file_size, info.compress_size) for info in infos)]
    if any(
        size > policy.ratio_floor_bytes and size > policy.max_compression_ratio * max(stored, 1)
        for size, stored in sizes
    ):
        raise IngestionError(FailureReason.TOO_LARGE, "zip_ratio_cap")


def _declarations(payload: bytes, infos: list[zipfile.ZipInfo]) -> Iterator[bytes]:
    """The content-types part and every relationships part, each read under a cap.

    These are where a package declares what its parts are. A VBA project stored under another
    name still has to be declared here for Office to load it.
    """
    wanted = [
        info
        for info in infos
        if info.filename.casefold() == _CONTENT_TYPES or info.filename.casefold().endswith(".rels")
    ]
    if len(wanted) > _MAX_DECLARATION_PARTS:
        raise IngestionError(FailureReason.TOO_LARGE, "zip_entry_cap")
    budget = _MAX_DECLARATION_BYTES
    try:
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            for info in wanted:
                limit = min(_MAX_PART_READ, budget)
                if info.file_size > limit:
                    raise IngestionError(FailureReason.TOO_LARGE, "zip_declaration_cap")
                with archive.open(info) as part:
                    data = part.read(limit + 1)
                if len(data) > limit:
                    raise IngestionError(FailureReason.TOO_LARGE, "zip_declaration_cap")
                budget -= len(data)
                yield data
    except _PART_READ_ERRORS:
        failure = IngestionError(FailureReason.CORRUPT, "zip_unreadable")
    except ZIP_READ_ERRORS as error:
        failure = zip_read_failure(error, "zip_unreadable")
    else:
        return
    raise failure  # outside the handlers, so the library's message is not chained to it (I-1)


def _ascii_encoding(label: str) -> bool:
    name = label.strip().lower().replace("-", "").replace("_", "")
    return name in _ASCII_ENCODINGS or name.startswith(_ASCII_ENCODING_FAMILIES)


def _declaration_text(data: bytes) -> str:
    """A declaration part as the text an XML reader sees, or `ooxml_declaration_unreadable`.

    A part in UTF-16 holds none of the ASCII that is looked for, so it is transcoded first.
    What cannot be read the way Office reads it is refused, not skipped: a part that does not
    start with markup, one that declares an encoding in which ASCII is spelt differently, and
    one with a DOCTYPE, whose entities could spell anything (OPC forbids them; Office agrees).
    """
    encoding = next((name for mark, name in _XML_ENCODINGS if data.startswith(mark)), "latin-1")
    text = data.decode(encoding, errors="replace").removeprefix(_UTF8_BOM).lstrip(_XML_SPACE)
    if not text:
        return text
    readable = text.startswith("<") and "<!DOCTYPE" not in text
    if readable and text.startswith("<?xml"):
        end = text.find("?>")
        declared = _XML_DECLARED_ENCODING.search(text, 0, end) if end > 0 else None
        readable = end > 0 and (declared is None or _ascii_encoding(declared[1]))
    if not readable:
        raise IngestionError(FailureReason.CORRUPT, "ooxml_declaration_unreadable")
    return text


def _resolved(text: str) -> str:
    """`text` with each numeric character reference replaced by the character it names."""
    if "&#" not in text:
        return text

    def character(match: re.Match[str]) -> str:
        code = int(match[1], 16) if match[1] else int(match[2])
        return chr(code) if code <= _MAX_CODE_POINT else match[0]

    return _CHARACTER_REFERENCE.sub(character, text)


def _off_machine(target: str) -> bool:
    """Whether `target`, read as it is written, is anything but a file on this machine."""
    value = "".join(target.translate(_CONTROL_CHARACTERS).split()).replace("\\", "/").lower()
    scheme = _URL_SCHEME.match(value)
    if scheme is None:
        return value.startswith("//")  # `\\server\share`, or a URL that borrows the scheme
    if len(scheme[1]) == 1:
        return False  # a drive letter
    if scheme[1] != "file":
        return True
    rest = value[len("file:") :]
    if not rest.startswith("//"):
        return False  # `file:/C:/...`: no host at all
    host, _, path = rest[2:].partition("/")
    # `file:////server/share` has an empty host and a UNC path behind it.
    return path.startswith("/") or not (host in _LOCAL_HOSTS or _DRIVE_HOST.fullmatch(host))


def _leaves_machine(target: str) -> bool:
    """Whether a relationship target is anything but a file on the machine that opens it.

    A template attached from a local folder (`file:///C:/Users/x/Templates/Letter.dotx`) is
    what Word writes for most documents and fetches nothing. Everything else can reach out:
    `http`, `https`, `ftp` and any other scheme (`mhtml:` and `ms-msdt:` have both carried
    exploits), a UNC path, and `file:` with a host that is not this machine. The target is
    read as written and with its percent-encoding undone, since Windows undoes it on the way
    to a path: `file:///%5C%5Cserver%5Cshare` is a UNC path too.
    """
    return _off_machine(target) or ("%" in target and _off_machine(unquote(target)))


def _remote_object(text: str) -> bool:
    """Whether a relationship of a remote kind (`_REMOTE_KINDS`) points off the machine.

    `TargetMode` is not consulted: a target that leaves the machine is refused whatever the
    mode says, so no spelling of `External` has to be recognised. Character references are
    resolved in each value once it is cut out, so a reference can neither close a quote nor
    hide a scheme. A tag that does not read as attributes all the way to its `>`, or that has
    no `Type`, is judged on all of its text, and one with no readable `Target` is taken to
    leave.
    """
    for tag in _RELATIONSHIP.finditer(text):
        at, end = tag.span(1)
        kinds: list[str] = []
        targets: list[str] = []
        while (attribute := _ATTRIBUTE.match(text, at, end)) is not None:
            at = attribute.end()
            name = attribute[1].lower()
            if name in ("type", "target"):
                values = kinds if name == "type" else targets
                values.append(_resolved(attribute[2] or attribute[3] or ""))
        whole = _TAG_END.match(text, at, end) is not None
        kind = (" ".join(kinds) if whole and kinds else _resolved(tag[1])).lower()
        if any(remote in kind for remote in _REMOTE_KINDS) and (
            not whole or not targets or any(_leaves_machine(target) for target in targets)
        ):
            return True
    return False


def _check_ooxml(payload: bytes, policy: IntakePolicy) -> None:
    """Refuse a DOCX, PPTX or XLSX that is a bomb, is locked, or carries code."""
    infos = zip_infos(payload)
    if infos is None:  # refine_container read this directory a moment ago
        raise IngestionError(FailureReason.CORRUPT, "zip_unreadable")
    _check_package_size(infos, len(payload), policy)
    if any(_unsafe_member(info.orig_filename) for info in infos):
        raise IngestionError(FailureReason.CORRUPT, "zip_unsafe_member_name")
    if any(info.flag_bits & _ZIP_ENCRYPTED_FLAG for info in infos):
        raise IngestionError(FailureReason.ENCRYPTED, "office_encrypted")
    if not policy.refuse_active_content:
        return
    names = [info.filename.casefold() for info in infos]
    if any(name.rsplit("/", 1)[-1] == "vbaproject.bin" for name in names):
        raise IngestionError(FailureReason.MACROS_PRESENT, "vba_project")
    if any(name.startswith(_XLM_FOLDERS) for name in names):
        raise IngestionError(FailureReason.MACROS_PRESENT, "xlm_macro_sheet")
    for data in _declarations(payload, infos):
        text = _declaration_text(data)
        declared = _resolved(text).lower()
        if any(marker in declared for marker in _MACRO_MARKERS):
            raise IngestionError(FailureReason.MACROS_PRESENT, "vba_project")
        if any(marker in declared for marker in _ACTIVEX_MARKERS):
            raise IngestionError(FailureReason.MACROS_PRESENT, "activex_control")
        if any(marker in declared for marker in _XLM_MARKERS):
            raise IngestionError(FailureReason.MACROS_PRESENT, "xlm_macro_sheet")
        if _remote_object(text):
            raise IngestionError(FailureReason.MACROS_PRESENT, "remote_template")


# ------------------------------------------------------------------------------------ PDF


def _has_name(data: bytes, name: bytes) -> bool:
    """Whether the PDF name `/name` occurs in `data`, whole, written plainly or with escapes."""
    return _PDF_NAME[name].search(data) is not None


def _name_positions(data: bytes, name: bytes) -> list[int]:
    """Where the name `/name` is written in `data`, plainly or with escapes, in order."""
    return [match.start() for match in _PDF_NAME[name].finditer(data)]


def _active_names(data: bytes, wanted: tuple[bytes, ...], limit: int | None = None) -> set[bytes]:
    """The names from `wanted` that `data` carries as active content (`_PDF_ACTIVE`).

    The same rules whether `data` is the file, the bytes outside its streams or a decoded
    object stream. With `limit`, only a name that starts before it is judged: the caller shows
    the rest again, with the bytes that follow them.
    """
    stop = len(data) if limit is None else limit
    found: set[bytes] = set()
    first = _PDF_ANY_ACTIVE.search(data)
    if first is None or first.start() >= stop:
        return found
    for name in wanted:
        match = _PDF_ACTIVE[name].search(data)
        if match is not None and match.start() < stop:
            found.add(name)
    return found


def _flate_only(dictionary: bytes) -> bool:
    """Whether a stream dictionary names one filter, directly, and it is Flate and nothing more.

    Anything else is data this module does not decode: another filter or a chain of them, a
    filter given by reference (`/Filter 9 0 R`), none at all, or parameters.
    """
    return (
        _PDF_UNREADABLE.search(dictionary) is None
        and len(_name_positions(dictionary, _PDF_FILTER)) == 1
        and len(_PDF_FLATE_FILTER.findall(dictionary)) == 1
    )


def _starts_another_stream(rest: bytes) -> bool:
    """Whether the bytes after a zlib stream hold a second one.

    Line ends and stray bytes there are ordinary and no reader looks at them. A second stream
    is not: most readers stop before it, one that goes on would read objects nobody searched.
    """
    try:
        return bool(zlib.decompressobj().decompress(rest.lstrip(b"\x00\t\n\x0c\r "), 1))
    except zlib.error:
        return False


def _scan_inflated(
    data: memoryview, budget: int, found: set[bytes], targets: set[int]
) -> tuple[int, bool]:
    """Inflate one Flate stream a piece at a time, adding the active names in it to `found` and
    what the Adobe Scan app's entries in it point at to `targets`.

    Returns how much was inflated, and whether `data` is one whole zlib stream that ends
    inside it and within `budget`. A stream that stops short has content nobody here read: a
    stored block can hold the bytes `endstream`, and the data was cut at the first of those.

    `zlib` gives nothing back from the call that fails, so a stream that breaks after it began
    is charged a whole piece for it. The first call asks for little, which leaves ciphertext
    (it fails there) free of charge.
    """
    inflater = zlib.decompressobj()
    window = rest = b""
    total = 0
    try:
        for at in range(0, len(data), _PDF_PIECE):
            pending = bytes(data[at : at + _PDF_PIECE])
            while not inflater.eof:
                room = _PDF_PIECE if total else _PDF_FIRST_PIECE
                piece = inflater.decompress(pending, room)
                pending = inflater.unconsumed_tail
                total += len(piece)
                if total > budget:
                    return total, False
                window += piece
                if len(window) > _PDF_PIECE:
                    found |= _active_names(window, _PDF_NAMES, len(window) - _PDF_OVERLAP)
                    targets |= entry_targets(window)
                    window = window[-_PDF_OVERLAP:]
                if not pending and len(piece) < room:
                    break
            if inflater.eof:
                rest = inflater.unused_data + bytes(data[at + _PDF_PIECE : at + 2 * _PDF_PIECE])
                break
    except zlib.error:
        return total + (_PDF_PIECE if total else 0), False
    found |= _active_names(window, _PDF_NAMES)
    targets |= entry_targets(window)
    return total, inflater.eof and not _starts_another_stream(rest)


class _ObjectStreams:
    """One pass over a PDF that reads every object stream and collects the active names in it.

    PDF 1.5 packs objects into compressed streams, so the names in them never appear in the
    raw bytes. Each `stream` keyword is taken with the text of its object: everything back to
    the object header before it. An object with `/Type /ObjStm`, or with `/N` and `/First`,
    is an object stream, and it is either inflated to its end and searched, or the file is
    unreadable (`readable` is False and the caller refuses it).

    What counts is all of the object's text and not only the text since the last `stream` or
    `endstream`, because both words can be written inside a dictionary without being the
    keyword: as a name (`/Upstream` at a line end), in a comment or in a string. Cutting the
    dictionary there once left `/N` on one side and `/First` on the other.

    That leaves the header as the weak point: the text `1 0 obj` can sit inside the dictionary
    too, in a string or a comment. So a header begins a new object only where one can begin:
    outside stream data, with `<<` and `>>` balanced since the last one, and with no `%`
    before it on its line. A header that fails this is skipped, which leaves more text in the
    object and never less. The `%` rule is what stops a header in a comment. A header inside
    a string leaves that string's `)` in an object that never opened it, and that is
    unreadable; the brackets only keep an honest string that mentions a header from getting
    that far.

    Only `stream` with a line end after it is read as the keyword, as the format has it. Some
    readers take any `stream`, so an object stream whose text runs into one of those is
    unreadable: its data would start where this pass did not look. Last, every `/ObjStm` in
    the file has to be in an object that was read: one that is not is a stream this pass did
    not see.

    In an `encrypted` file a stream that cannot be read is ciphertext, or parameters of it, and
    is passed over. The inflating budget holds there too: ciphertext does not inflate, so a
    file that spends the budget is not what it says it is.

    The pass is linear: every byte is counted once and searched once for each name.
    """

    def __init__(self, payload: bytes, found: set[bytes], *, encrypted: bool = False) -> None:
        self._payload = payload
        self._found = found
        self.targets: set[int] = set()
        """The objects the Adobe Scan app's entries in the streams point at (`pdf_notes`)."""
        self._encrypted = encrypted
        self._typed = _name_positions(payload, _PDF_OBJECT_STREAM)
        self._claimed = 0  # how many of `_typed` were in an object that was read
        self._streams = 0
        self._budget = _PDF_MAX_INFLATED
        self._marks = _PDF_MAX_STRING_MARKS
        self._loose = -1  # the last `stream` in the object with no line end after it
        self._unread = False  # an object stream's text ran into one of those
        self._in_data = False
        self._seen = 0  # brackets and lines are accounted for up to here
        self._open = 0  # `<<` less `>>` in the object, outside stream data
        self._line = -1  # the last line end before `_seen`, and the last `%`
        self._percent = -1
        self._begin(0)

    def _begin(self, at: int) -> None:
        """A new object, whose text begins at `at`."""
        self._object = at
        self._noted = at  # the object's text has been taken in up to here
        self._keys: set[bytes] = set()  # which of `/N` and `/First` it has
        self._depth = 0  # how many strings deep the text is at `_noted`
        self._escaped = -1  # the byte after a backslash: not a parenthesis, whatever it is
        self._torn = False  # it closes a string it never opened
        self._read = False  # its stream was read as an object stream
        self._seen = at
        self._open = 0

    def readable(self) -> bool:
        """Read every object stream. False if one, or the structure around it, cannot be."""
        payload = self._payload
        for keyword in _PDF_KEYWORD.finditer(payload):
            at = keyword.start()
            if keyword[0] == b"obj":
                self._header(at)
            elif at >= 3 and payload.startswith(b"end", at - 3):
                self._data_ends(keyword.end())
            else:
                stream = _PDF_STREAM.match(payload, at)
                if stream is None:
                    self._loose = at
                elif not self._stream(at, stream.end()) and (
                    not self._encrypted or self._budget < 0
                ):
                    return False
        self._settle()
        return self._encrypted or (not self._unread and self._claimed == len(self._typed))

    def _header(self, at: int) -> None:
        """Begin a new object after the header whose `obj` is at `at`, if it is one."""
        if self._in_data:
            return
        payload = self._payload
        if at >= 3 and payload.startswith(b"end", at - 3):
            # `endobj`: a `<<` the object left open (in a string, say) is not carried on, or
            # no header after it would count. Brackets guard nothing: see the class note.
            self._follow_lines(at)
            self._open = 0
            return
        end = at + 3
        header = _PDF_OBJ.search(payload, max(0, at - _PDF_OBJ_REACH), end)
        if header is None:
            return
        seen, to = self._seen, max(self._seen, header.start())
        self._open += payload.count(b"<<", seen, to) - payload.count(b">>", seen, to)
        self._follow_lines(to)
        if self._open == 0 and self._percent <= self._line:
            self._settle()
            self._begin(end)

    def _follow_lines(self, to: int) -> None:
        """Move `_seen` to `to`, keeping the last line end and the last `%` before it."""
        payload, seen = self._payload, self._seen
        self._line = max(self._line, payload.rfind(b"\n", seen, to), payload.rfind(b"\r", seen, to))
        self._percent = max(self._percent, payload.rfind(b"%", seen, to))
        self._seen = to

    def _data_ends(self, at: int) -> None:
        """An `endstream` that ends at `at`: objects are written again from here.

        The object itself goes on, since this may be the word in a comment and not the end of
        any data. For the same reason the `%` of that comment is kept: a header after it on
        the same line is no header.
        """
        if self._in_data:
            self._in_data = False
            self._follow_lines(at)
            self._open = 0

    def _take_in(self, to: int) -> None:
        """Read the object's text up to `to`: which keys it has, and how its strings add up."""
        payload, noted, keys = self._payload, self._noted, self._keys
        for key in _PDF_OBJECT_STREAM_KEYS:
            if key not in keys and _PDF_NAME[key].search(payload, noted, to) is not None:
                keys.add(key)
        self._torn = self._torn or self._closes_unopened_string(noted, to)
        self._noted = to

    def _is_object_stream(self, to: int) -> bool:
        """Whether the object's text up to `to` is the dictionary of an object stream."""
        typed = self._typed
        return len(self._keys) == len(_PDF_OBJECT_STREAM_KEYS) or (
            bisect_left(typed, to) > bisect_left(typed, self._object)
        )

    def _settle(self) -> None:
        """Mark the file unreadable if an object stream ran into a `stream` not read as one."""
        if self._loose >= 0:
            self._take_in(self._loose)
            self._unread = self._unread or self._is_object_stream(self._loose)
            self._loose = -1

    def _stream(self, at: int, data: int) -> bool:
        """The `stream` keyword at `at`, whose data starts at `data`. False is unreadable."""
        payload = self._payload
        self._settle()
        self._take_in(at)
        self._in_data = True
        if self._torn:
            return False
        if not self._is_object_stream(at):
            return True  # what its data holds are not objects
        if self._read or at - self._object > _PDF_MAX_DICTIONARY:
            return False  # a second keyword in one object stream, or too much dictionary
        self._read = True
        self._claimed += bisect_left(self._typed, at) - bisect_left(self._typed, self._object)
        self._streams += 1
        if self._streams > _PDF_MAX_OBJECT_STREAMS or not _flate_only(payload[self._object : at]):
            return False
        end = payload.find(b"endstream", data)
        packed = memoryview(payload)[data : len(payload) if end < 0 else end]
        size, whole = _scan_inflated(packed, self._budget, self._found, self.targets)
        self._budget -= size
        return whole

    def _closes_unopened_string(self, start: int, end: int) -> bool:
        """Whether the object's text from `start` to `end` has a `)` outside any string.

        A backslash outside a string counts the same. Text read from a real header never has
        either. Text read from a header that is inside a string of a longer dictionary always
        does: that string still has to close. Strings are followed only to refuse, never to
        skip what is in them.
        """
        payload = self._payload
        for mark in _PDF_STRING_MARK.finditer(payload, start, end):
            at = mark.start()
            if at == self._escaped:
                continue
            self._marks -= 1
            byte = payload[at]
            if self._marks < 0:
                return True  # more strings than any real file has; give up on it
            if byte == 0x28:  # (
                self._depth += 1
            elif self._depth == 0:
                return True
            elif byte == 0x5C:  # backslash: the next byte is not a parenthesis
                self._escaped = at + 1
            else:
                self._depth -= 1
        return False


def _outside_streams(payload: bytes) -> bytes:
    """The file with every stream's data cut out: the bytes where objects are written."""
    kept: list[bytes] = []
    cursor = 0
    for match in _PDF_STREAM.finditer(payload):
        if match.start() < cursor:
            continue  # the keyword inside a stream's own data
        kept.append(payload[cursor : match.end()])
        end = payload.find(b"endstream", match.end())
        cursor = len(payload) if end < 0 else end
    kept.append(payload[cursor:])
    return b"".join(kept)


def _check_pdf(payload: bytes, policy: IntakePolicy) -> None:
    """Refuse a PDF that is locked or that carries JavaScript, a launch action or an attachment.

    A signature and an extension say nothing about any of these (ISO 32000-1, 7.11.4 and
    12.6.4). A false positive costs the owner a re-export without the feature; a false
    negative puts active content in front of everyone allowed to open the original.
    """
    # The encryption dictionary is never inside an object stream (7.5.7), so the raw bytes
    # are the whole answer for it.
    encrypted = _has_name(payload, _PDF_ENCRYPT)
    if encrypted and policy.refuse_pdf_encryption:
        raise IngestionError(FailureReason.ENCRYPTED, "pdf_encrypted")
    if not policy.refuse_active_content:
        return
    found = _active_names(payload, _PDF_WIDE_NAMES)
    found |= _active_names(_outside_streams(payload), _PDF_NARROW_NAMES)
    # An encrypted file's object streams are ciphertext, so a profile that lets encryption
    # through cannot refuse the ones it cannot read: that would turn away every owner-password
    # PDF it means to admit. Active content in real ciphertext gets past this gate under such
    # a profile. `/Encrypt` proves nothing by itself, so whatever does inflate is searched.
    packed: set[bytes] = set()
    streams = _ObjectStreams(payload, packed, encrypted=encrypted)
    if not streams.readable():
        raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "pdf_unscannable")
    # An embedded file is a stream, so its own name is never inside an object stream: there it
    # is something else, and no exception is made. Nor for ciphertext, which proves nothing.
    noted = not encrypted and _EMBEDDED not in packed and _EMBEDDED in found
    found |= packed
    foreign = found & {b"EmbeddedFiles", *_PDF_FOREIGN}
    if (
        noted
        and not foreign
        and _PDF_ANY_FOREIGN.search(payload) is None
        and only_scan_notes(payload, _PDF_ACTIVE[_EMBEDDED], streams.targets)
    ):
        found.discard(_EMBEDDED)
    for name, detail in _PDF_ACTIVE_NAMES:
        if name in found:
            raise IngestionError(FailureReason.MACROS_PRESENT, detail)


# ---------------------------------------------------------------------------------- images


def png_size(payload: bytes) -> tuple[int, int] | None:
    """Width and height from the IHDR chunk; None when the header is too short or not one."""
    if len(payload) < 24 or payload[12:16] != b"IHDR":
        return None
    width, height = struct.unpack_from(">II", payload, 16)
    return width, height


def jpeg_size(payload: bytes) -> tuple[int, int] | None:
    """Width and height from the first start-of-frame segment; None if there is none."""
    at = 2
    for _ in range(_JPEG_MAX_SEGMENTS):
        if at + 4 > len(payload) or payload[at] != 0xFF:
            return None
        marker = payload[at + 1]
        if marker == 0xFF:  # fill byte before a marker
            at += 1
            continue
        if marker in _JPEG_SOF:
            if at + 9 > len(payload):
                return None
            height, width = struct.unpack_from(">HH", payload, at + 5)
            return width, height
        if marker in (0xD9, 0xDA):  # end of image, or scan data with no frame before it
            return None
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:  # markers with no length
            at += 2
            continue
        (length,) = struct.unpack_from(">H", payload, at + 2)
        if length < 2:
            return None
        at += 2 + length
    return None


def _check_image(payload: bytes, media_type: str, policy: IntakePolicy) -> tuple[int, int]:
    """The image's pixel size from its header, refused when missing, empty or over the cap.

    A 40 KiB PNG can declare 60,000 x 60,000 pixels; whatever decodes it would allocate ten
    gigabytes. The header is read here and nothing is decoded.
    """
    size = png_size(payload) if media_type == PNG_MEDIA_TYPE else jpeg_size(payload)
    if size is None or min(size) < 1:
        raise IngestionError(FailureReason.CORRUPT, "image_header")
    if size[0] * size[1] > policy.max_image_pixels:
        raise IngestionError(FailureReason.TOO_LARGE, "image_pixel_cap")
    return size


# ---------------------------------------------------------------------------------- the gate


def _check_name(filename: str | None, policy: IntakePolicy) -> CheckedName | None:
    if filename is None:
        if policy.require_filename:
            raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "filename_missing")
        return None
    name = check_filename(filename)
    if not name.extension:
        if policy.require_filename:
            raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "extension_missing")
    elif name.extension not in policy.allowed_extensions:
        raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "extension_not_allowed")
    return name


def admit(
    payload: bytes,
    filename: str | None,
    policy: IntakePolicy,
    *,
    declared_media_type: str | None = None,
) -> IntakeReport:
    """Admit `payload` under `policy` and report what it is, or raise a typed refusal.

    Cheapest checks first, and nothing is inflated until the size and the name have passed. It
    is CPU work over the whole payload (a hash, and a scan of a PDF), so an async caller runs
    it in a thread.
    """
    if not payload:
        raise IngestionError(FailureReason.EMPTY_DOCUMENT, "empty_file")
    if policy.max_bytes is not None and len(payload) > policy.max_bytes:
        raise IngestionError(FailureReason.TOO_LARGE, "byte_cap_exceeded")
    name = _check_name(filename, policy)
    extension = name.extension if name is not None else ""

    media_type = _agree(_sniff(payload), extension)
    if media_type not in policy.allowed_media_types:
        raise IngestionError(FailureReason.TYPE_NOT_ALLOWED, "media_type_not_allowed")
    _check_declared(declared_media_type, media_type)

    image_size: tuple[int, int] | None = None
    if media_type in OOXML_MEDIA_TYPES:
        _check_ooxml(payload, policy)
    elif media_type == PDF_MEDIA_TYPE:
        _check_pdf(payload, policy)
    elif media_type in IMAGE_MEDIA_TYPES:
        image_size = _check_image(payload, media_type, policy)

    return IntakeReport(
        media_type=media_type,
        size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
        extension=extension,
        name=name,
        image_size=image_size,
    )


def check_page_limit(page_count: int | None, policy: IntakePolicy) -> None:
    """Refuse a document with more pages than the profile reads (`too_many_pages`).

    Called once an extractor has counted the pages: counting them needs a parser, and no
    parser runs in the gate. An unknown count (an unpaged format) passes.
    """
    if policy.max_pages is not None and page_count is not None and page_count > policy.max_pages:
        raise IngestionError(FailureReason.TOO_MANY_PAGES, "page_cap_exceeded")
