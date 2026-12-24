"""Detect the MIME of an uploaded file from its own bytes (ADR 0023).

Chat-attached uploads (``POST /api/v1/chats/{id}/attachments``) carry a declared MIME,
but a client can lie about it: naming a Windows executable ``invoice.pdf`` and sending
``application/pdf`` does not make it a PDF. ``sniff`` returns the MIME it actually
recognises; ``verify`` compares that against what the client said, and refuses the mismatch.

The whitelist is the same four kinds the Vault port enforces (PDF, DOCX, TXT, JSON): anything
else returns ``None`` here rather than being rendered as text, so a stray ``.exe`` cannot
reach an extractor via a plausible extension.
"""

from __future__ import annotations

import codecs
import json
import zipfile
from io import BytesIO
from typing import Final

PDF_MIME: Final = "application/pdf"
DOCX_MIME: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TXT_MIME: Final = "text/plain"
JSON_MIME: Final = "application/json"

ALLOWED_MIMES: Final = frozenset({PDF_MIME, DOCX_MIME, TXT_MIME, JSON_MIME})

# How many bytes to inspect for the text-family tests. 1 MiB is enough to tell JSON from TXT
# on any realistic file while keeping the sniff bounded against a 20 MiB attachment.
_TEXT_PEEK_BYTES = 1024 * 1024

# Control characters a text file may contain. Everything else outside printable ASCII is only
# allowed when the bytes decode cleanly as UTF-8; the TXT sniff rejects a file whose bytes
# contain, say, NUL (0x00) so a binary-with-plausible-extension does not slip through.
_TEXT_CONTROL_WHITELIST: Final = frozenset({0x09, 0x0A, 0x0D})  # TAB, LF, CR


def _looks_like_docx(payload: bytes) -> bool:
    """A ZIP whose entries include ``word/document.xml`` (the Office XML wordprocessing marker).

    Checking the entry names rejects an ``xlsx`` or ``pptx`` renamed to ``.docx``, and a plain
    ``.zip`` carrying arbitrary files.
    """
    try:
        with zipfile.ZipFile(BytesIO(payload)) as zf:
            names = set(zf.namelist())
    except (zipfile.BadZipFile, OSError):
        return False
    return "word/document.xml" in names and "[Content_Types].xml" in names


def _try_decode_utf8(payload: bytes, *, truncated: bool = False) -> str | None:
    """UTF-8 strictly, honouring a BOM. Returns ``None`` on any decode error.

    ``truncated``: ``payload`` is a prefix cut at an arbitrary byte, so an incomplete
    multi-byte sequence at its very end is the cut, not an error (#458: Odia and Devanagari
    characters are 3 bytes, so a 1 MiB cut lands inside one two times in three). Invalid bytes
    anywhere else still fail.
    """
    body = payload.removeprefix(b"\xef\xbb\xbf")
    try:
        if truncated:
            return codecs.getincrementaldecoder("utf-8")().decode(body, final=False)
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _is_text_safe(text: str) -> bool:
    """Reject stray C0 controls (NUL, bell, etc.), DEL and C1 controls; allow TAB/LF/CR."""
    return not any(
        (code < 0x20 and code not in _TEXT_CONTROL_WHITELIST) or 0x7F <= code <= 0x9F
        for code in map(ord, text)
    )


def _looks_like_json(payload: bytes) -> bool:
    """The whole payload parses as JSON. We parse rather than heuristic-match on the first
    character so a ``.pdf`` file that happens to start with ``{`` is not reported as JSON.
    """
    text = _try_decode_utf8(payload)
    if text is None:
        return False
    stripped = text.lstrip()
    if not stripped or stripped[0] not in "{[":
        return False
    try:
        json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        return False
    return True


def _looks_like_text(payload: bytes) -> bool:
    """A UTF-8-decodable file with no stray control bytes, inspected up to ``_TEXT_PEEK_BYTES``.

    An empty payload is not text here: the API refuses an empty upload outright, so the
    sniffer should not report it as any kind.
    """
    if not payload:
        return False
    head = payload[:_TEXT_PEEK_BYTES]
    text = _try_decode_utf8(head, truncated=len(payload) > _TEXT_PEEK_BYTES)
    return text is not None and _is_text_safe(text)


def sniff(payload: bytes) -> str | None:
    """Return the ADR 0023 MIME this payload actually looks like, or ``None``.

    Order of checks: signatures first (PDF, DOCX), text family last (JSON then TXT). A payload
    that matches none returns ``None`` — the API refuses the upload rather than guess.
    """
    if payload.startswith(b"%PDF-"):
        return PDF_MIME
    if payload[:4] == b"PK\x03\x04" and _looks_like_docx(payload):
        return DOCX_MIME
    # JSON before TXT: a JSON file is also valid text, but we want the stricter kind to win.
    if _looks_like_json(payload):
        return JSON_MIME
    if _looks_like_text(payload):
        return TXT_MIME
    return None


def verify(payload: bytes, declared_mime: str) -> bool:
    """Whether what the client declared matches what the bytes actually are.

    The API answers ``415 unsupported_media`` when this returns ``False``: the file is not
    what it claims to be, so no extractor should see it.
    """
    if declared_mime not in ALLOWED_MIMES:
        return False
    return sniff(payload) == declared_mime
