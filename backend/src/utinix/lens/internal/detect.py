"""Decide what a file actually is.

A client-declared content type is never trusted: it is attacker-controlled in every upload
path, and the cheapest way to get a parser to read something it should not is to rename the
file. Magic bytes decide; the extension is a tiebreak used only when no signature matches.

No new dependency: a signature table here is small, auditable and enough for the formats the
router handles. `python-magic` would add a native libmagic build to every image for this.
"""

from __future__ import annotations

import codecs
import io
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass
from typing import Literal

from utinix.lens.internal.failures import FailureReason, IngestionError

UNKNOWN_MEDIA_TYPE = "application/octet-stream"

PDF_MEDIA_TYPE = "application/pdf"
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# A ZIP that has `[Content_Types].xml` but none of the three main parts above: XLSB, XPS, VSDX and
# the like. It is a document package, not an archive, so it is never expanded as one.
OPC_PACKAGE_MEDIA_TYPE = "application/x-opc-package"
OLE_MEDIA_TYPE = "application/x-ole-storage"
# A password-protected DOCX, PPTX or XLSX is an OLE container holding this stream (UTF-16LE name).
_OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ENCRYPTED_PACKAGE = "EncryptedPackage".encode("utf-16-le")
_OPC_CONTENT_TYPES = "[Content_Types].xml"
# The formats the Docling extractor parses, each with the suffix of the name Docling is shown.
DOCLING_SUFFIXES: dict[str, str] = {
    PDF_MEDIA_TYPE: ".pdf",
    DOCX_MEDIA_TYPE: ".docx",
    PPTX_MEDIA_TYPE: ".pptx",
}
DOCLING_MEDIA_TYPES = frozenset(DOCLING_SUFFIXES)

# Exact top-level part names only. A part such as `evil/word/document.xml` is just a file in
# a folder of some other archive, and Office itself would not open it.
_OOXML_MAIN_PARTS: dict[str, str] = {
    "word/document.xml": DOCX_MEDIA_TYPE,
    "ppt/presentation.xml": PPTX_MEDIA_TYPE,
    "xl/workbook.xml": XLSX_MEDIA_TYPE,
}

# Real Office files hold a few hundred parts at most; a central directory larger than this is
# a bomb or not an Office file, and listing it would cost memory for nothing.
_MAX_ZIP_ENTRIES = 10_000
# The central directory is what `ZipFile` parses in full before any cap can be checked, so its
# size is read from the end-of-central-directory record first. 4 MiB is far above any real
# Office file's directory and bounds the parse time and memory.
_MAX_ZIP_DIRECTORY_BYTES = 4 * 1024 * 1024
_EOCD_SIGNATURE = b"PK\x05\x06"
_EOCD_MIN_BYTES = 22
# The record is 22 bytes plus a comment of at most 65,535 bytes, all at the end of the file.
_EOCD_SEARCH_BYTES = 65_535 + _EOCD_MIN_BYTES
_ZIP64_ENTRIES = 0xFFFF
_ZIP64_DIRECTORY_BYTES = 0xFFFFFFFF

DetectionSource = Literal["magic", "extension", "content", "unknown"]

# The only control characters that occur in real text. Every other character below U+0020,
# plus DEL and the C1 block, marks a binary file: see `_looks_textual`.
_TEXTUAL_CONTROL = frozenset("\t\n\r\f\x1b")

# How much of a cp1252 decode must be ASCII before we believe it. cp1252 maps all but five
# bytes, so a successful decode is almost no evidence on its own.
_ASCII_TEXT_RATIO_THRESHOLD = 0.9

# Real PDF readers accept up to about a kilobyte of junk before `%PDF-`, and files with a
# mail header or a stray blank line in front of the signature exist in the wild. Searching
# instead of anchoring is safe here and only here, for two reasons: the token is long enough
# to be unlikely by accident, and requiring the version digits (`%PDF-1.7`) keeps prose that
# merely names the signature out. Misrouting prose to the PDF parser costs a typed failure;
# misrouting a scanned PDF to the text guess costs a document silently flattened into prose.
# No other signature is searched: `PK\x03\x04` or `\x1f\x8b` can appear in a sentence, and a
# ZIP's own central directory sits at the end of the file, not inside the sniff window.
_PDF_SCAN_LIMIT = 1024
_VERSIONED_PDF = re.compile(rb"%PDF-\d\.\d")

# Order carries no meaning: each entry is matched at offset 0 and no signature is a prefix of
# another, so at most one can ever match. The grouping below is for a human reader.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", PDF_MEDIA_TYPE),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
    (b"{\\rtf", "application/rtf"),
    (b"%!PS", "application/postscript"),
    (b"\x1f\x8b", "application/gzip"),
    (b"BZh", "application/x-bzip2"),
    (_OLE_SIGNATURE, OLE_MEDIA_TYPE),  # legacy .doc/.xls/.msg
    # ZIP last among containers: DOCX, PPTX, XLSX and ODF are all ZIPs, so a handler that
    # claims application/zip must look inside to tell them apart. All three local-header
    # variants count: an empty archive starts `PK\x05\x06` and a spanned one `PK\x07\x08`,
    # and without them those files fell through to the printable-ratio guess.
    (b"PK\x03\x04", "application/zip"),
    (b"PK\x05\x06", "application/zip"),
    (b"PK\x07\x08", "application/zip"),
)

_EXTENSIONS: dict[str, str] = {
    ".txt": "text/plain",
    ".text": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
    ".xml": "application/xml",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".eml": "message/rfc822",
    # Binary formats belong here too. The extension is only a tiebreak, reached when no
    # signature matched, but without these entries a truncated or corrupt binary could not be
    # rescued by its name at all: the printable-ratio guess decided instead and a PDF became
    # prose. Each maps to the media type its signature already uses, so a handler sees the
    # same type whichever path found it. The ZIP-based Office formats map to application/zip
    # for that reason: a handler claiming it must look inside regardless.
    ".pdf": PDF_MEDIA_TYPE,
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".tiff": "image/tiff",
    ".tif": "image/tiff",
    ".zip": "application/zip",
    ".docx": "application/zip",
    ".pptx": "application/zip",
    ".xlsx": "application/zip",
    ".rtf": "application/rtf",
    ".ps": "application/postscript",
    ".gz": "application/gzip",
    ".bz2": "application/x-bzip2",
    ".doc": OLE_MEDIA_TYPE,
    ".xls": OLE_MEDIA_TYPE,
    ".msg": OLE_MEDIA_TYPE,
}


@dataclass(frozen=True, slots=True)
class DetectedType:
    """What the file is, and how confidently we know it.

    `source` matters downstream: a type known only from its extension deserves a handler
    that fails loudly rather than one that assumes its input is well-formed.
    """

    media_type: str
    source: DetectionSource


def detect_type(head: bytes, filename: str | None) -> DetectedType:
    """Identify `head`, the first bytes of a file, preferring signatures to the filename."""
    for signature, media_type in _SIGNATURES:
        if head.startswith(signature):
            return DetectedType(media_type=media_type, source="magic")

    if _VERSIONED_PDF.search(head[:_PDF_SCAN_LIMIT]) is not None:
        return DetectedType(media_type=PDF_MEDIA_TYPE, source="magic")

    if filename:
        _, dot, suffix = filename.rpartition(".")
        if dot:
            media_type = _EXTENSIONS.get(f".{suffix.lower()}")
            if media_type is not None:
                return DetectedType(media_type=media_type, source="extension")

    # Last resort: plain text carries no signature at all, and neither do Markdown, CSV or
    # HTML. Without this, a caller who omits the filename gets every text document
    # quarantined as unsupported. Ranked below the extension so a .csv still reaches the
    # tabular handler rather than being flattened into prose.
    if _looks_textual(head):
        return DetectedType(media_type="text/plain", source="content")

    return DetectedType(media_type=UNKNOWN_MEDIA_TYPE, source="unknown")


_ZIP64_LOCATOR_SIGNATURE = b"PK\x06\x07"
_ZIP64_LOCATOR_BYTES = 20


def _directory_is_bounded(payload: bytes) -> bool:
    """True when the end-of-central-directory record declares a directory we will list.

    Reads only the record at the tail, never the directory. No record, ZIP64 markers (the real
    counts live elsewhere) or a declared size or entry count over the caps all say no.
    """
    tail_start = max(0, len(payload) - _EOCD_SEARCH_BYTES)
    position = payload.rfind(_EOCD_SIGNATURE, tail_start)
    if position < 0 or len(payload) - position < _EOCD_MIN_BYTES:
        return False
    # zipfile swaps in the ZIP64 record's count, size and offset when a locator sits right
    # before the EOCD, so the counts below would be a lie. Real OOXML is never ZIP64. With
    # fewer than 20 bytes before the EOCD we cannot tell, so refuse that too.
    if position < _ZIP64_LOCATOR_BYTES or (
        payload[position - _ZIP64_LOCATOR_BYTES : position].startswith(_ZIP64_LOCATOR_SIGNATURE)
    ):
        return False
    entries, directory_bytes = struct.unpack_from("<HI", payload, position + 10)
    if entries == _ZIP64_ENTRIES or directory_bytes == _ZIP64_DIRECTORY_BYTES:
        return False
    return entries <= _MAX_ZIP_ENTRIES and directory_bytes <= _MAX_ZIP_DIRECTORY_BYTES


def _read_names(payload: bytes) -> list[zipfile.ZipInfo] | None:
    """The central directory's entries, or None when it is not a bounded, readable ZIP.

    Only the directory is parsed; nothing is decompressed. Anything corrupt or oversized is None.
    """
    if not _directory_is_bounded(payload):
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            infos = archive.infolist()
    except (zipfile.BadZipFile, ValueError, EOFError, NotImplementedError):
        # ValueError covers a UTF-8-flagged name that is not UTF-8, NotImplementedError an
        # entry that asks for a newer ZIP version. Either way it is just a ZIP.
        return None
    return infos if len(infos) <= _MAX_ZIP_ENTRIES else None


def refine_container(payload: bytes, detected: DetectedType) -> DetectedType:
    """Tell DOCX, PPTX and XLSX apart from a plain ZIP by their part names.

    Only the central directory is read (`namelist`); nothing is decompressed, and the directory
    is not even opened until its declared size is known to be small. Anything that is not a ZIP,
    is corrupt, or is oversized comes back unchanged. A ZIP with `[Content_Types].xml` but no
    DOCX/PPTX/XLSX main part is an unknown OPC package (XLSB, XPS, VSDX): it is typed as such so
    it is refused rather than expanded as an archive. It is CPU work on the whole payload, so
    async callers run it in a thread.
    """
    if detected.media_type != "application/zip":
        return detected
    infos = _read_names(payload)
    if infos is None:
        return detected
    names = {info.filename for info in infos}
    for part, media_type in _OOXML_MAIN_PARTS.items():
        if part in names:
            return DetectedType(media_type=media_type, source="content")
    if _OPC_CONTENT_TYPES in names:
        return DetectedType(media_type=OPC_PACKAGE_MEDIA_TYPE, source="content")
    return detected


def zip_infos(payload: bytes) -> list[zipfile.ZipInfo] | None:
    """The central directory's entries (nothing decompressed), or None if not a bounded ZIP.

    For the intake gate, which reads each entry's declared sizes, flags and name before any
    parser expands the package.
    """
    return _read_names(payload)


def declared_unpacked_size(payload: bytes) -> int | None:
    """Total uncompressed size the ZIP directory declares, or None if it is not a bounded ZIP.

    The cap built on this sum holds even when the directory lies, but only while every read goes
    through stdlib `zipfile`: `ZipExtFile` stops at the declared `file_size` and checks the
    CRC-32 at the end of the stream, so a member that under-declares its size raises
    `BadZipFile` rather than expanding without bound, and one that over-declares is simply
    refused by the cap. Do not read members with another ZIP library or a raw inflater.
    """
    infos = _read_names(payload)
    return None if infos is None else sum(info.file_size for info in infos)


def zip_part_names(payload: bytes) -> list[str] | None:
    """Part names from the central directory (nothing decompressed), or None if not a bounded ZIP.

    Lets an extractor count slides or sheets before a library loads the whole package.
    """
    infos = _read_names(payload)
    return None if infos is None else [info.filename for info in infos]


# Raised by `zipfile` when reading a member, outside `BadZipFile`: a ZipCrypto-encrypted member
# (RuntimeError), a method it cannot inflate (NotImplementedError) and a corrupt deflate stream
# (zlib.error). Caught only around the open/read sites, never as a blanket handler.
ZIP_READ_ERRORS = (RuntimeError, NotImplementedError, zlib.error)


def zip_read_failure(error: Exception, detail_code: str) -> IngestionError:
    """The typed failure for an error in `ZIP_READ_ERRORS`; carries no message text (I-1).

    A ZipCrypto "password-protected" member is ENCRYPTED. A corrupt stream or an unknown
    compression method (Office writes only stored and deflate) is CORRUPT.
    """
    if isinstance(error, RuntimeError) and re.search(r"encrypted|password", str(error), re.I):
        return IngestionError(FailureReason.ENCRYPTED, "office_encrypted")
    return IngestionError(FailureReason.CORRUPT, detail_code)


def is_encrypted_office(payload: bytes) -> bool:
    """True for a password-protected Office file: OLE with an EncryptedPackage stream."""
    return payload.startswith(_OLE_SIGNATURE) and _ENCRYPTED_PACKAGE in payload


def check_office_container(payload: bytes, media_type: str) -> None:
    """Refuse the Office-shaped inputs no extractor can read, with a typed failure.

    A password-protected Office file is an OLE container with an `EncryptedPackage` stream
    (ENCRYPTED, whatever the extension says); an unknown OPC package is UNSUPPORTED_TYPE. Any
    other input passes. Nothing here reads document text.
    """
    if media_type == OPC_PACKAGE_MEDIA_TYPE:
        raise IngestionError(FailureReason.UNSUPPORTED_TYPE, "ooxml_variant")
    if media_type == OLE_MEDIA_TYPE and is_encrypted_office(payload):
        raise IngestionError(FailureReason.ENCRYPTED, "office_encrypted")


def looks_textual(window: bytes) -> bool:
    """Whether `window`, the start of a file, really decodes as text (see `_looks_textual`).

    The intake gate calls this on a far larger window than the routing sniff, so a binary tail
    behind a prose preamble is refused before any extractor sees it.
    """
    return _looks_textual(window)


def _looks_textual(head: bytes) -> bool:
    """True when `head` really decodes as text, so routing it to the text handler is safe.

    Counting printable bytes is not enough: it accepts DEL and all of 0x80-0xFF with no
    validation, which let a binary payload behind a prose preamble reach the text extractor,
    keep its control characters verbatim and be indexed as a successful ingest. The test here
    is the decode the extractor will itself attempt, applied to the sniff window:

    1. A NUL anywhere is decisive. No text encoding this pipeline accepts produces one.
    2. UTF-8 strict (incremental, so the window may cut a character in half) is tried first.
       Random bytes effectively never form valid UTF-8, so a clean decode is strong evidence;
       all that remains is to reject control characters.
    3. Only if that fails do we try cp1252, the same last resort `extractors.text.decode`
       uses. cp1252 maps all but five bytes, so success proves almost nothing on its own and
       the payload must also be at least 90% ASCII - enough for Windows-authored prose with
       accents or smart quotes, not enough for a run of high bytes that happens to map.

    Control characters are rejected outright rather than tolerated up to a ratio: they do not
    occur in text of any encoding, so even a handful mean the file is binary, and tolerating
    any fraction is precisely what let an ASCII preamble carry a binary tail. A file wrongly
    quarantined here is recoverable - give it an extension or a declared type - while a binary
    indexed as prose is discovered only when someone reads an answer quoting garbage.
    """
    if not head or b"\x00" in head:
        return False
    text = _decode_utf8_window(head)
    if text:
        return not any(_is_control(char) for char in text)
    return _plausible_cp1252(head)


def _decode_utf8_window(head: bytes) -> str | None:
    """Strict UTF-8 decode of a sniff window, tolerating a character cut in half at the end.

    Returns None when the bytes are not UTF-8, and "" when the window holds nothing but an
    incomplete sequence - too little evidence either way, so the caller falls through.
    """
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        return decoder.decode(head, final=False)
    except UnicodeDecodeError:
        return None


def _plausible_cp1252(head: bytes) -> bool:
    """True when `head` reads as Windows-authored text: decodable, clean and mostly ASCII."""
    try:
        text = head.decode("cp1252")
    except UnicodeDecodeError:
        return False
    if any(_is_control(char) for char in text):
        return False
    ascii_text = sum(1 for char in text if char.isascii())
    return ascii_text / len(text) >= _ASCII_TEXT_RATIO_THRESHOLD


def _is_control(char: str) -> bool:
    """True for a control character that no text file of ours contains."""
    code = ord(char)
    return (code < 0x20 or 0x7F <= code <= 0x9F) and char not in _TEXTUAL_CONTROL
