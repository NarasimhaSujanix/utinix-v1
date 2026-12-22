"""Content sniffing. A client-declared type is never trusted; magic bytes decide."""

from __future__ import annotations

import io
import random
import struct
import zipfile

import pytest

from utinix.lens.internal import detect
from utinix.lens.internal.detect import (
    DOCX_MEDIA_TYPE,
    PPTX_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
    DetectedType,
    detect_type,
    refine_container,
)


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


def test_printable_text_without_a_filename_falls_back_to_plain_text() -> None:
    """Text, Markdown, CSV and HTML carry no signature: without this they are all unroutable."""
    found = detect_type(b"The tariff rate is 4.5 per unit.\n", None)
    assert found == DetectedType(media_type="text/plain", source="content")


def test_binary_without_a_filename_does_not_become_text() -> None:
    assert detect_type(bytes(range(32)) * 8, None).source == "unknown"


def test_an_extension_still_beats_the_text_fallback() -> None:
    found = detect_type(b"slab,rate\n0-100,4.5\n", "tariff.csv")
    assert found == DetectedType(media_type="text/csv", source="extension")


def test_an_empty_payload_with_no_filename_is_unknown() -> None:
    assert detect_type(b"", None) == DetectedType(
        media_type="application/octet-stream", source="unknown"
    )


def test_an_extensionless_text_file_still_resolves_by_content() -> None:
    """A LICENSE or README with no extension is text and should ingest, not quarantine."""
    assert detect_type(b"plain content", "LICENSE") == DetectedType(
        media_type="text/plain", source="content"
    )


def test_an_extensionless_binary_file_is_unknown() -> None:
    assert detect_type(bytes(range(32)) * 8, "blob").source == "unknown"


# --- Binary payloads must never reach the text handler -----------------------------------


def test_a_nul_byte_means_binary_however_much_ascii_surrounds_it() -> None:
    """A NUL never appears in text; one is enough to disqualify the whole payload."""
    assert detect_type(b"README: generated report\n" * 20 + b"\x00\x01\x02\x03", None) == (
        DetectedType(media_type="application/octet-stream", source="unknown")
    )


def test_an_ascii_preamble_does_not_rescue_a_binary_payload() -> None:
    """The reported case: a prose preamble filled the sniff window, so the tail rode in free.

    The slice mirrors `pipeline._SNIFF_BYTES`: detection sees 512 bytes while the extractor
    gets the whole payload, which is what made the preamble so effective a disguise.
    """
    payload = b"README: generated report\n" * 20 + b"\x01\x02\x03\x7f\xfe" * 2000
    assert detect_type(payload[:512], None).source == "unknown"


def test_a_few_stray_control_bytes_in_otherwise_clean_prose_are_still_binary() -> None:
    """No NUL and a 99% printable ratio, yet C0 bytes do not occur in text of any encoding."""
    assert detect_type(b"tariff report " * 30 + b"\x01\x02\x03\x04", None).source == "unknown"


def test_a_run_of_high_bytes_is_not_text_even_though_cp1252_decodes_it() -> None:
    """cp1252 maps nearly every byte, so a bare decode proves nothing: 600 * 0x92 is binary."""
    assert detect_type(b"\x92" * 600, None).source == "unknown"


@pytest.mark.parametrize(
    "payload",
    [
        "विद्युत शुल्क".encode(),
        "विद्युत शुल्क अनुसूची प्रभावी तिथि".encode(),
        "Tarif: ₹4.50 per unit\n".encode(),
    ],
)
def test_valid_utf8_multibyte_text_is_text(payload: bytes) -> None:
    """Non-Latin scripts are the normal case here, not an edge case."""
    assert detect_type(payload, None) == DetectedType(media_type="text/plain", source="content")


@pytest.mark.parametrize(
    "payload",
    [b"caf\xe9 tariff", b"caf\xe9 tariff schedule for the quarter\r\n"],
)
def test_cp1252_text_is_text(payload: bytes) -> None:
    """Windows-authored text decodes via the same cp1252 fallback the extractor uses."""
    assert detect_type(payload, None) == DetectedType(media_type="text/plain", source="content")


def test_utf8_text_truncated_mid_character_is_still_text() -> None:
    """The caller passes a fixed sniff window, which can cut a multi-byte character in half."""
    payload = "विद्युत शुल्क अनुसूची".encode()[:20]
    assert detect_type(payload, None).media_type == "text/plain"


def test_an_empty_payload_is_not_text() -> None:
    assert detect_type(b"", None).source == "unknown"


def test_random_buffers_are_almost_never_mistaken_for_text() -> None:
    """Guards the false-positive rate of the content fallback, the measure of defect 1."""
    rng = random.Random(20251216)  # noqa: S311 - sampling the predicate, not generating secrets
    trials = 2000
    passed = sum(
        1
        for _ in range(trials)
        if detect_type(bytes(rng.randrange(256) for _ in range(512)), None).media_type
        == "text/plain"
    )
    assert passed / trials <= 0.001


# --- Routing a signature that is not at offset 0, and binary extensions ---------------------


def test_a_pdf_with_leading_junk_is_still_a_pdf() -> None:
    """Readers accept junk before `%PDF-`, and such files exist; flattening one loses the scan."""
    payload = b"\n\n%PDF-1.7\n1 0 obj\n<<>>\nendobj\n" + b"x" * 400
    assert detect_type(payload, "order.pdf") == DetectedType(
        media_type="application/pdf", source="magic"
    )


def test_a_junk_prefixed_pdf_beats_a_lying_extension() -> None:
    payload = b"junk" * 50 + b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    assert detect_type(payload, "quarterly.csv").media_type == "application/pdf"


def test_prose_naming_the_pdf_signature_is_not_a_pdf() -> None:
    """A doc that mentions `%PDF-` must not be routed to the PDF parser; a version is required."""
    payload = b"Magic bytes: a PDF starts with %PDF- within the first kilobyte.\n"
    assert detect_type(payload, None) == DetectedType(media_type="text/plain", source="content")


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("scan.pdf", "application/pdf"),
        ("logo.PNG", "image/png"),
        ("photo.jpg", "image/jpeg"),
        ("photo.jpeg", "image/jpeg"),
        ("anim.gif", "image/gif"),
        ("page.tiff", "image/tiff"),
        ("page.tif", "image/tiff"),
        ("bundle.zip", "application/zip"),
        ("order.docx", "application/zip"),
        ("deck.pptx", "application/zip"),
        ("sheet.xlsx", "application/zip"),
        ("letter.rtf", "application/rtf"),
        ("thread.msg", "application/x-ole-storage"),
    ],
)
def test_a_binary_extension_is_a_tiebreak_when_the_magic_is_missed(
    filename: str, expected: str
) -> None:
    """Without these the printable-ratio guess decided, and a scanned PDF became prose."""
    assert detect_type(b"plain content", filename) == DetectedType(
        media_type=expected, source="extension"
    )


@pytest.mark.parametrize("head", [b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"])
def test_every_zip_local_header_variant_is_a_zip(head: bytes) -> None:
    """An empty or spanned archive is still a ZIP and must not fall through to the guess."""
    assert detect_type(head + b"\x00" * 20, None) == DetectedType(
        media_type="application/zip", source="magic"
    )


_ZIP = DetectedType(media_type="application/zip", source="magic")


def _zip_with(*names: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, b"x")
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("part", "expected"),
    [
        ("word/document.xml", DOCX_MEDIA_TYPE),
        ("ppt/presentation.xml", PPTX_MEDIA_TYPE),
        ("xl/workbook.xml", XLSX_MEDIA_TYPE),
    ],
)
def test_ooxml_container_is_refined(part: str, expected: str) -> None:
    payload = _zip_with("[Content_Types].xml", part)
    assert refine_container(payload, _ZIP) == DetectedType(media_type=expected, source="content")


def test_plain_zip_stays_zip() -> None:
    assert refine_container(_zip_with("a.txt", "b/c.txt"), _ZIP) == _ZIP


def test_corrupt_zip_stays_zip() -> None:
    assert refine_container(b"PK\x03\x04" + b"junk" * 20, _ZIP) == _ZIP


def test_nested_part_name_is_not_ooxml() -> None:
    assert refine_container(_zip_with("evil/word/document.xml"), _ZIP) == _ZIP


def test_oversized_archive_stays_zip() -> None:
    names = [f"f{i}.txt" for i in range(10_001)] + ["word/document.xml"]
    assert refine_container(_zip_with(*names), _ZIP) == _ZIP


def test_non_zip_is_untouched() -> None:
    pdf = DetectedType(media_type="application/pdf", source="magic")
    assert refine_container(_zip_with("word/document.xml"), pdf) is pdf


def _eocd(entries: int, directory_bytes: int) -> bytes:
    return b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, entries, entries, directory_bytes, 0, 0)


def _forbid_zipfile(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the central directory must not be parsed")

    monkeypatch.setattr(detect.zipfile, "ZipFile", refuse)


@pytest.mark.parametrize(
    "record",
    [
        _eocd(1, 5 * 1024 * 1024),
        _eocd(0xFFFF, 100),
        _eocd(1, 0xFFFFFFFF),
        _eocd(10_001, 100),
    ],
    ids=["directory-over-cap", "zip64-entries", "zip64-size", "entries-over-cap"],
)
def test_a_declared_oversized_directory_is_not_parsed(
    record: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _zip_with("word/document.xml") + record
    _forbid_zipfile(monkeypatch)
    assert refine_container(payload, _ZIP) == _ZIP


def test_a_zip64_locator_before_the_end_record_is_not_parsed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CPython takes the counts from the ZIP64 record when a locator precedes the EOCD."""
    base = _zip_with("word/document.xml")
    body, eocd = base[:-22], base[-22:]
    zip64_record = b"PK\x06\x06" + struct.pack(
        "<QHHIIQQQQ", 44, 45, 45, 0, 0, 60_000, 60_000, 100, 0
    )
    locator = b"PK\x06\x07" + struct.pack("<IQI", 0, len(body), 1)
    payload = body + zip64_record + locator + _eocd(1, 100) + eocd[22:]
    _forbid_zipfile(monkeypatch)
    assert refine_container(payload, _ZIP) == _ZIP


def test_a_zip_without_an_end_record_is_not_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    _forbid_zipfile(monkeypatch)
    assert refine_container(b"PK\x03\x04" + b"junk" * 20, _ZIP) == _ZIP


def test_a_utf8_flagged_invalid_name_stays_zip() -> None:
    payload = bytearray(_zip_with("aaaa.txt").replace(b"aaaa.txt", b"\xff\xfe\xfd\xfc.txt"))
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        payload[payload.index(signature) + flag_offset + 1] |= 0x08  # the UTF-8 name flag, 0x800
    with pytest.raises(UnicodeDecodeError):
        zipfile.ZipFile(io.BytesIO(bytes(payload)))
    assert refine_container(bytes(payload), _ZIP) == _ZIP
