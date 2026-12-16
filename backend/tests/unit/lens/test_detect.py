"""Content sniffing. A client-declared type is never trusted; magic bytes decide."""

from __future__ import annotations

import pytest

from utinix.lens.internal.detect import DetectedType, detect_type


def test_magic_bytes_win_over_a_lying_extension() -> None:
    found = detect_type(b"%PDF-1.7\n...", "quarterly.csv")
    assert found == DetectedType(media_type="application/pdf", source="magic")


def test_extension_is_used_only_when_no_signature_matches() -> None:
    found = detect_type(b"col_a,col_b\n1,2\n", "data.csv")
    assert found == DetectedType(media_type="text/csv", source="extension")


def test_unknown_when_neither_signature_nor_extension_resolves() -> None:
    assert detect_type(b"\x00\x01\x02\x03", None).source == "unknown"


def test_detection_reads_only_the_head() -> None:
    assert detect_type(b"%PDF-", "x").media_type == "application/pdf"


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (b"PK\x03\x04", "application/zip"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"II*\x00", "image/tiff"),
        (b"MM\x00*", "image/tiff"),
        (b"{\\rtf1", "application/rtf"),
    ],
)
def test_known_signatures(head: bytes, expected: str) -> None:
    assert detect_type(head, None).media_type == expected


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("notes.txt", "text/plain"),
        ("README.md", "text/markdown"),
        ("page.html", "text/html"),
        ("feed.xml", "application/xml"),
        ("sheet.tsv", "text/tab-separated-values"),
        ("NOTES.TXT", "text/plain"),
    ],
)
def test_known_extensions(filename: str, expected: str) -> None:
    assert detect_type(b"plain content", filename).media_type == expected


def test_an_empty_payload_with_no_filename_is_unknown() -> None:
    assert detect_type(b"", None) == DetectedType(
        media_type="application/octet-stream", source="unknown"
    )


def test_a_filename_without_an_extension_is_unknown() -> None:
    assert detect_type(b"plain content", "LICENSE").source == "unknown"
