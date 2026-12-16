"""Decide what a file actually is.

A client-declared content type is never trusted: it is attacker-controlled in every upload
path, and the cheapest way to get a parser to read something it should not is to rename the
file. Magic bytes decide; the extension is a tiebreak used only when no signature matches.

No new dependency: a signature table here is small, auditable and enough for the formats the
router handles. `python-magic` would add a native libmagic build to every image for this.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

UNKNOWN_MEDIA_TYPE = "application/octet-stream"

DetectionSource = Literal["magic", "extension", "unknown"]

# Checked in order. Longer, more specific signatures come first.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "application/pdf"),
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
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/x-ole-storage"),  # legacy .doc/.xls/.msg
    # ZIP last among containers: DOCX, PPTX, XLSX and ODF are all ZIPs, so a handler that
    # claims application/zip must look inside to tell them apart.
    (b"PK\x03\x04", "application/zip"),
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

    if filename:
        _, dot, suffix = filename.rpartition(".")
        if dot:
            media_type = _EXTENSIONS.get(f".{suffix.lower()}")
            if media_type is not None:
                return DetectedType(media_type=media_type, source="extension")

    return DetectedType(media_type=UNKNOWN_MEDIA_TYPE, source="unknown")
