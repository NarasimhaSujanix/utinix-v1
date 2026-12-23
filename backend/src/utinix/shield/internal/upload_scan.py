"""Scan a chat-attached upload before Lens ingests it (ADR 0023).

The port layer caps bytes and the Lens MIME sniffer confirms the declared type; this module
is the last gate before extraction. It runs:

* universal EICAR match (the AV test signature; a real scanner would catch it too),
* an optional plug-in ``MalwareScanner`` for signature engines (clamd, YARA, cloud API),
* format-aware policy rules that refuse carriers we will not ingest regardless of the
  scanner's verdict: encrypted PDFs, PDFs with ``/JavaScript`` or ``/EmbeddedFile`` objects,
  DOCX with ``word/vbaProject.bin`` (macros), DOCX that are not valid ZIPs.

Reasons are stable codes (``UploadBlockReason``); the API maps them to HTTP status (I-1,
no user content in logs or errors).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import zipfile
from io import BytesIO

from utinix.shield.ports import (
    MalwareScanner,
    Outcome,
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

    The scan is a byte search for the PDF name tokens. False positives are acceptable: the
    user re-exports the PDF without the feature, which is also how a real DLP would act.
    """
    if _contains_name(payload, b"/Encrypt"):
        return UploadVerdict(Outcome.BLOCK, reason="pdf_encrypted", rail="pdf_policy")
    if _contains_name(payload, b"/JavaScript") or _contains_name(payload, b"/JS"):
        return UploadVerdict(Outcome.BLOCK, reason="pdf_javascript", rail="pdf_policy")
    if _contains_name(payload, b"/EmbeddedFile"):
        return UploadVerdict(Outcome.BLOCK, reason="pdf_embedded_file", rail="pdf_policy")
    return None


_PDF_NAME_DELIMITERS = frozenset(b" \t\r\n/<([>")


def _contains_name(payload: bytes, token: bytes) -> bool:
    """A PDF name token is followed by a delimiter (space, newline, ``/``, ``(``, ``<``).

    Matching on the delimiter avoids ``/JavaScript`` falsely firing on ``/JavaScriptxyz``.
    """
    start = 0
    name_len = len(token)
    while True:
        idx = payload.find(token, start)
        if idx < 0:
            return False
        after = idx + name_len
        if after >= len(payload) or payload[after] in _PDF_NAME_DELIMITERS:
            return True
        start = idx + 1


def _scan_docx(payload: bytes) -> UploadVerdict | None:
    """DOCX is a ZIP; refuse one that will not open, or that carries a macro project."""
    try:
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return UploadVerdict(Outcome.BLOCK, reason="docx_bad_zip", rail="docx_policy")
    if "word/vbaProject.bin" in names:
        return UploadVerdict(Outcome.BLOCK, reason="macro_enabled", rail="docx_policy")
    return None


__all__ = ["scan_upload"]
