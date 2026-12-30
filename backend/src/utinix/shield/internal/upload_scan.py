"""Scan a chat-attached upload before Lens ingests it (ADR 0023).

The port layer caps bytes and the Lens MIME sniffer confirms the declared type; this module
is the last gate before extraction. It runs:

* universal EICAR match (the AV test signature; a real scanner would catch it too),
* an optional plug-in ``MalwareScanner`` for signature engines (clamd, YARA, cloud API),
* format-aware policy rules that refuse carriers we will not ingest regardless of the
  scanner's verdict: encrypted PDFs, PDFs with ``/JavaScript`` or ``/EmbeddedFile`` objects
  (names decoded, compressed object streams inflated), DOCX with a VBA project (macros), and
  DOCX that are not valid ZIPs.

Reasons are stable codes (``UploadBlockReason``); the API maps them to HTTP status (I-1,
no user content in logs or errors).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
import zipfile
import zlib
from io import BytesIO

from utinix.shield.ports import (
    MalwareScanner,
    Outcome,
    UploadBlockReason,
    UploadVerdict,
)
from utinix.vault.ports import ATTACHMENT_MIME, MAX_ATTACHMENT_BYTES

# The EICAR anti-malware test file. Scanning for its byte string is a standard way to
# confirm an AV scanner's path is wired. The constant is assembled with ``+`` so the full
# signature never sits as one literal in source, which keeps file-level AV tools quiet.
_EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

_PDF_MIME = ATTACHMENT_MIME["pdf"]
_DOCX_MIME = ATTACHMENT_MIME["docx"]
_TXT_MIME = ATTACHMENT_MIME["txt"]
_JSON_MIME = ATTACHMENT_MIME["json"]
_WHITELIST: frozenset[str] = frozenset(ATTACHMENT_MIME.values())


async def scan_upload(
    payload: bytes,
    mime: str,
    *,
    scanner: MalwareScanner | None = None,
) -> UploadVerdict:
    """Return PASS when the upload may proceed to Lens, or BLOCK with a stable reason.

    ``mime`` must already be the MIME sniffer's verified type; a value outside the
    attachment whitelist is refused as ``unsupported_mime``.
    """
    universal = _universal_checks(payload, mime)
    if universal is not None:
        return universal

    format_verdict = _format_checks(payload, mime)
    if format_verdict is not None:
        return format_verdict

    if scanner is not None:
        plugged = await scanner.scan(payload, mime)
        if plugged.blocked():
            return plugged

    return UploadVerdict(Outcome.PASS)


def _universal_checks(payload: bytes, mime: str) -> UploadVerdict | None:
    if len(payload) > MAX_ATTACHMENT_BYTES:
        return UploadVerdict(Outcome.BLOCK, reason="upload_too_large", rail="size_cap")
    if mime not in _WHITELIST:
        return UploadVerdict(Outcome.BLOCK, reason="unsupported_mime", rail="mime_whitelist")
    if _EICAR in payload:
        return UploadVerdict(Outcome.BLOCK, reason="malware_eicar", rail="eicar")
    return None


def _format_checks(payload: bytes, mime: str) -> UploadVerdict | None:
    if mime == _PDF_MIME:
        return _scan_pdf(payload)
    if mime == _DOCX_MIME:
        return _scan_docx(payload)
    return None


def _scan_pdf(payload: bytes) -> UploadVerdict | None:
    """Refuse PDFs we will not ingest: encrypted, or carrying JavaScript or embedded files.

    Names are compared after decoding ``#xx`` escapes (``/J#61vaScript`` is ``/JavaScript``,
    PDF 32000 section 7.3.5), and objects packed into compressed object streams (``/ObjStm``,
    PDF 1.5+) are decompressed and scanned too, since their names never appear in the raw
    bytes (#459). An object stream that cannot be decoded, or that expands past
    ``_MAX_INFLATED_BYTES``, is refused: unread objects might hold anything (fail closed).
    False positives are acceptable: the user re-exports the PDF without the feature, which is
    also how a real DLP would act.
    """
    inflated = _object_stream_contents(payload)
    if inflated is None:
        return UploadVerdict(Outcome.BLOCK, reason="pdf_unscannable", rail="pdf_policy")
    names = _pdf_names(payload)
    for chunk in inflated:
        names |= _pdf_names(chunk)
    for name, reason in _PDF_BLOCKED_NAMES:
        if name in names:
            return UploadVerdict(Outcome.BLOCK, reason=reason, rail="pdf_policy")
    return None


# Checked in this order, so an encrypted PDF reports `pdf_encrypted` whatever else it holds.
_PDF_BLOCKED_NAMES: tuple[tuple[bytes, UploadBlockReason], ...] = (
    (b"Encrypt", "pdf_encrypted"),
    (b"JavaScript", "pdf_javascript"),
    (b"JS", "pdf_javascript"),
    (b"EmbeddedFile", "pdf_embedded_file"),
    (b"EmbeddedFiles", "pdf_embedded_file"),
)
# A PDF name: "/" then regular characters up to whitespace or a delimiter (section 7.2.2).
_PDF_NAME = re.compile(rb"/([^\x00\t\n\x0c\r ()<>\[\]{}/%]*)")
_PDF_HEX_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})")
_PDF_STREAM = re.compile(rb"(?<!end)stream(?:\r\n|\n|\r)")  # not `endstream`
_PDF_OBJ = re.compile(rb"\d+\s+\d+\s+obj\b")
_PDF_FILTERS = frozenset(
    {
        b"FlateDecode", b"Fl", b"ASCIIHexDecode", b"AHx", b"ASCII85Decode", b"A85",
        b"LZWDecode", b"LZW", b"RunLengthDecode", b"RL", b"CCITTFaxDecode", b"CCF",
        b"JBIG2Decode", b"DCTDecode", b"DCT", b"JPXDecode", b"Crypt",
    }
)  # fmt: skip
_MAX_DICT_LOOKBACK = 8192  # bytes before `stream` searched for the object's dictionary
_MAX_INFLATED_BYTES = 32 * 1024 * 1024  # all object streams together; a bomb stops here


def _pdf_names(data: bytes) -> set[bytes]:
    """Every name in ``data`` with its ``#xx`` escapes decoded."""
    return {
        _PDF_HEX_ESCAPE.sub(lambda m: bytes([int(m[1], 16)]), match[1])
        for match in _PDF_NAME.finditer(data)
    }


def _object_stream_contents(payload: bytes) -> list[bytes] | None:
    """The decoded bytes of every ``/ObjStm`` stream, or ``None`` if one cannot be decoded.

    An unfiltered object stream needs nothing: its names are already in the raw bytes.
    """
    contents: list[bytes] = []
    budget = _MAX_INFLATED_BYTES
    for match in _PDF_STREAM.finditer(payload):
        names = _pdf_names(_stream_dictionary(payload, match.start()))
        if b"ObjStm" not in names:
            continue
        filters = names & _PDF_FILTERS
        if not filters:
            continue
        if not filters <= {b"FlateDecode", b"Fl"}:
            return None  # a filter we do not decode here
        end = payload.find(b"endstream", match.end())
        data = payload[match.end() : end if end >= 0 else len(payload)]
        inflated = _inflate(data, budget)
        if inflated is None:
            return None
        budget -= len(inflated)
        contents.append(inflated)
    return contents


def _stream_dictionary(payload: bytes, stream_at: int) -> bytes:
    """The bytes from the nearest ``N G obj`` before ``stream_at`` up to it: the dictionary."""
    window_start = max(0, stream_at - _MAX_DICT_LOOKBACK)
    window = payload[window_start:stream_at]
    starts = [m.end() for m in _PDF_OBJ.finditer(window)]
    return window[starts[-1] :] if starts else window


def _inflate(data: bytes, budget: int) -> bytes | None:
    """zlib-inflate at most ``budget`` bytes; ``None`` if corrupt or it would exceed that."""
    inflater = zlib.decompressobj()
    try:
        out = inflater.decompress(data, budget + 1)
    except zlib.error:
        return None
    if len(out) > budget or inflater.unconsumed_tail:
        return None
    return out


# Markers of a VBA project in a DOCX, matched in lower case wherever the package declares
# parts: the content types, and every relationships file. A renamed part still has to be
# declared as a VBA project for Word to load it (#459).
_DOCX_MACRO_MARKERS = (
    b"application/vnd.ms-office.vbaproject",  # the VBA project part's content type
    b"/relationships/vbaproject",  # the relationship that points at it
    b"macroenabled",  # a macro-enabled main document or template content type
)
_MAX_DOCX_PART_READ = 1024 * 1024  # declarations are small; never inflate more than this


def _scan_docx(payload: bytes) -> UploadVerdict | None:
    """DOCX is a ZIP; refuse one that will not open, or that carries a macro project."""
    macro = UploadVerdict(Outcome.BLOCK, reason="macro_enabled", rail="docx_policy")
    try:
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            names = archive.namelist()
            if any(name.rsplit("/", 1)[-1].casefold() == "vbaproject.bin" for name in names):
                return macro
            for name in names:
                if name == "[Content_Types].xml" or name.endswith(".rels"):
                    with archive.open(name) as part:
                        declared = part.read(_MAX_DOCX_PART_READ).lower()
                    if any(marker in declared for marker in _DOCX_MACRO_MARKERS):
                        return macro
    # RuntimeError: an encrypted entry ("password required"); we never read what we cannot
    # open, and an escaping error would leave a chat file claimed forever (#644 review).
    except (zipfile.BadZipFile, zlib.error, NotImplementedError, EOFError, RuntimeError):
        return UploadVerdict(Outcome.BLOCK, reason="docx_bad_zip", rail="docx_policy")
    return None


__all__ = ["scan_upload"]
