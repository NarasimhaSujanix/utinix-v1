"""The intake gate: every OWASP file-upload rule Lens owns, with the bypass each one stops."""

from __future__ import annotations

import bz2
import contextlib
import io
import lzma
import os
import re
import struct
import time
import zipfile
import zlib
from dataclasses import replace
from typing import cast

import pytest

from tests.unit.lens.office_builder import minimal_docx, minimal_pptx
from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.lens.internal import intake
from utinix.lens.internal.detect import (
    DOCX_MEDIA_TYPE,
    PDF_MEDIA_TYPE,
    PPTX_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.intake import (
    EXTENSIONS,
    JPEG_MEDIA_TYPE,
    PNG_MEDIA_TYPE,
    IntakePolicy,
    admit,
    check_page_limit,
)

_MIB = 1024 * 1024
POLICY = IntakePolicy(allowed_media_types=frozenset(EXTENSIONS), max_bytes=8 * _MIB, max_pages=50)
PDF = minimal_pdf(["The licensee shall maintain supply."])
DOCX = minimal_docx([("", "Security deposit is refundable.")])
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _refused(
    payload: bytes,
    filename: str | None,
    policy: IntakePolicy = POLICY,
    *,
    declared: str | None = None,
) -> tuple[FailureReason, str]:
    with pytest.raises(IngestionError) as info:
        admit(payload, filename, policy, declared_media_type=declared)
    return info.value.reason, info.value.detail_code


def _with_parts(
    package: bytes, parts: dict[str, bytes], *, stored: frozenset[str] = frozenset()
) -> bytes:
    """`package` with `parts` added or replaced, under exactly the names given.

    The name is set on the entry after it is made, because `ZipInfo` would otherwise cut it at
    a NUL and, on Windows, turn its backslashes into slashes. Parts in `stored` are not
    compressed.
    """
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(package)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            if info.filename not in parts:
                target.writestr(info, source.read(info))
        for name, data in parts.items():
            entry = zipfile.ZipInfo("part")
            entry.filename = entry.orig_filename = name
            entry.compress_type = zipfile.ZIP_STORED if name in stored else zipfile.ZIP_DEFLATED
            target.writestr(entry, data)
    return out.getvalue()


def _docx_part(name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(DOCX)) as archive:
        return archive.read(name)


def _png(width: int, height: int) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = b"IHDR" + header
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", len(header))
        + chunk
        + struct.pack(">I", zlib.crc32(chunk))
    )


def _jpeg(width: int, height: int) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + bytes(9)
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def _pdf_with(trailer_extra: bytes = b"", body_extra: bytes = b"") -> bytes:
    """A small text PDF with extra bytes spliced in before `%%EOF`."""
    return PDF.replace(b"%%EOF", body_extra + trailer_extra + b"\n%%EOF")


# ------------------------------------------------------------------ admission


@pytest.mark.parametrize(
    ("payload", "filename", "media_type"),
    [
        (PDF, "order.pdf", PDF_MEDIA_TYPE),
        (PDF, None, PDF_MEDIA_TYPE),
        (DOCX, "note.docx", DOCX_MEDIA_TYPE),
        (minimal_pptx(["Slide one"]), "deck.pptx", PPTX_MEDIA_TYPE),
        (b"plain words here\n", "a.txt", "text/plain"),
        (b"plain words here\n", None, "text/plain"),
        (b"# Title\n\nbody\n", "a.md", "text/markdown"),
        (b"a,b\n1,2\n", "a.csv", "text/csv"),
        (b'{"a": 1}', "a.json", "application/json"),
        (b"<root><a>1</a></root>", "a.xml", "application/xml"),
        (b"<html><p>hi</p></html>", "a.HTM", "text/html"),
        (_png(100, 80), "scan.png", PNG_MEDIA_TYPE),
        (_jpeg(640, 480), "scan.JPEG", JPEG_MEDIA_TYPE),
    ],
)
def test_allowed_files_are_admitted(payload: bytes, filename: str | None, media_type: str) -> None:
    report = admit(payload, filename, POLICY)
    assert report.media_type == media_type
    assert report.size_bytes == len(payload)
    assert len(report.sha256) == 64


def test_report_carries_the_hash_and_the_checked_name() -> None:
    report = admit(PDF, "Order 17.PDF", POLICY)
    assert report.extension == ".pdf"
    assert report.name is not None
    assert report.name.display_name == "Order 17.PDF"
    assert admit(PDF, "other.pdf", POLICY).sha256 == report.sha256


def test_utf16_text_with_a_byte_order_mark_is_text() -> None:
    payload = "\u0928\u092e\u0938\u094d\u0924\u0947 tariff order".encode("utf-16")
    assert admit(payload, "a.txt", POLICY).media_type == "text/plain"


def test_image_size_comes_from_the_header() -> None:
    assert admit(_png(100, 80), "a.png", POLICY).image_size == (100, 80)
    assert admit(_jpeg(640, 480), "a.jpg", POLICY).image_size == (640, 480)


# ------------------------------------------------------------------ size and name


def test_empty_file() -> None:
    assert _refused(b"", "a.pdf") == (FailureReason.EMPTY_DOCUMENT, "empty_file")


def test_size_cap_is_checked_before_anything_is_read() -> None:
    small = replace(POLICY, max_bytes=10)
    assert _refused(PDF, "a.pdf", small) == (FailureReason.TOO_LARGE, "byte_cap_exceeded")


def test_unsafe_filename_is_refused_before_the_bytes_are_looked_at() -> None:
    assert _refused(PDF, "../a.pdf") == (FailureReason.TYPE_NOT_ALLOWED, "filename_path_separator")
    assert _refused(PDF, "a.php.pdf") == (
        FailureReason.TYPE_NOT_ALLOWED,
        "filename_double_extension",
    )


def test_extension_outside_the_allowlist() -> None:
    assert _refused(PDF, "a.exe") == (FailureReason.TYPE_NOT_ALLOWED, "extension_not_allowed")
    assert _refused(b"x = 1\n", "a.py") == (FailureReason.TYPE_NOT_ALLOWED, "extension_not_allowed")
    assert _refused(DOCX, "a.docm") == (FailureReason.TYPE_NOT_ALLOWED, "extension_not_allowed")


def test_filename_required_by_the_chat_profile() -> None:
    strict = replace(POLICY, require_filename=True)
    assert _refused(PDF, None, strict) == (FailureReason.TYPE_NOT_ALLOWED, "filename_missing")
    assert _refused(PDF, "order", strict) == (FailureReason.TYPE_NOT_ALLOWED, "extension_missing")
    assert admit(PDF, "order.pdf", strict).media_type == PDF_MEDIA_TYPE


def test_allowlist_narrows_by_profile() -> None:
    only_pdf = replace(POLICY, allowed_media_types=frozenset({PDF_MEDIA_TYPE}))
    assert _refused(DOCX, "a.docx", only_pdf) == (
        FailureReason.TYPE_NOT_ALLOWED,
        "extension_not_allowed",
    )
    assert _refused(DOCX, None, only_pdf) == (
        FailureReason.TYPE_NOT_ALLOWED,
        "media_type_not_allowed",
    )


# ------------------------------------------------------------------ type: bytes decide


def test_renamed_executable() -> None:
    exe = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00" + bytes(200)
    assert _refused(exe, "invoice.pdf") == (FailureReason.TYPE_NOT_ALLOWED, "executable")
    assert _refused(b"\x7fELF\x02\x01\x01" + bytes(60), "a.txt") == (
        FailureReason.TYPE_NOT_ALLOWED,
        "executable",
    )
    assert _refused(b"#!/bin/sh\nrm -rf /\n", "notes.txt") == (
        FailureReason.TYPE_NOT_ALLOWED,
        "executable",
    )


def test_prose_that_starts_like_a_signature_is_still_text() -> None:
    assert admit(b"MZ Rao wrote this circular.\n", "a.txt", POLICY).media_type == "text/plain"
    assert admit(b"#! not a script, a heading\n", "a.md", POLICY).media_type == "text/markdown"
    assert admit(b"MSCF is the short name of the fund.\n", "a.txt", POLICY).media_type == (
        "text/plain"
    )


def test_bytes_of_one_type_named_as_another() -> None:
    assert _refused(PDF, "a.docx") == (FailureReason.TYPE_MISMATCH, "extension_mismatch")
    assert _refused(DOCX, "a.pdf") == (FailureReason.TYPE_MISMATCH, "extension_mismatch")
    assert _refused(DOCX, "a.xlsx") == (FailureReason.TYPE_MISMATCH, "extension_mismatch")
    assert _refused(_png(10, 10), "a.jpg") == (FailureReason.TYPE_MISMATCH, "extension_mismatch")


def test_text_named_as_a_binary_type() -> None:
    assert _refused(b"just some words\n", "a.pdf") == (
        FailureReason.TYPE_MISMATCH,
        "text_with_binary_extension",
    )


def test_binary_with_no_signature_is_never_rescued_by_its_name() -> None:
    blob = bytes(range(256)) * 8
    assert _refused(blob, "a.pdf") == (FailureReason.TYPE_NOT_ALLOWED, "unrecognised_content")
    assert _refused(blob, "a.txt") == (FailureReason.TYPE_NOT_ALLOWED, "unrecognised_content")


def test_binary_tail_behind_a_text_preamble() -> None:
    payload = b"An ordinary first page of prose.\n" * 60 + b"\x00\x01\x02\x03" * 400
    assert _refused(payload, "a.txt") == (FailureReason.TYPE_NOT_ALLOWED, "unrecognised_content")


def test_declared_content_type_can_refuse_but_never_admit() -> None:
    assert admit(PDF, "a.pdf", POLICY, declared_media_type="application/pdf").media_type == (
        PDF_MEDIA_TYPE
    )
    assert _refused(PDF, "a.pdf", declared="text/plain") == (
        FailureReason.TYPE_MISMATCH,
        "declared_type_mismatch",
    )
    exe = b"MZ\x90\x00" + bytes(100)
    assert _refused(exe, "a.pdf", declared="application/pdf") == (
        FailureReason.TYPE_NOT_ALLOWED,
        "executable",
    )


@pytest.mark.parametrize(
    "declared",
    ["application/octet-stream", "", "application/vnd.ms-excel", "TEXT/CSV; charset=utf-8"],
)
def test_declared_types_that_prove_nothing_are_ignored(declared: str) -> None:
    assert admit(b"a,b\n1,2\n", "a.csv", POLICY, declared_media_type=declared).media_type == (
        "text/csv"
    )


# ------------------------------------------------------------------ archives


def _plain_zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize(
    "payload",
    [
        _plain_zip({"a.txt": b"hello"}),
        b"\x1f\x8b\x08\x00" + bytes(20),
        b"BZh91AY&SY" + bytes(20),
        b"7z\xbc\xaf\x27\x1c" + bytes(20),
        b"Rar!\x1a\x07\x00" + bytes(20),
        b"\xfd7zXZ\x00" + bytes(20),
        bytes(257) + b"ustar\x0000" + bytes(100),
    ],
)
def test_every_archive_is_refused(payload: bytes) -> None:
    assert _refused(payload, None) == (FailureReason.ARCHIVE_NOT_SUPPORTED, "archive")


def test_zip_named_docx_is_an_archive_not_a_document() -> None:
    payload = _plain_zip({"evil/word/document.xml": b"<x/>"})
    assert _refused(payload, "a.docx") == (FailureReason.ARCHIVE_NOT_SUPPORTED, "archive")


def test_legacy_and_unknown_office_packages() -> None:
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600)
    assert _refused(ole, None) == (FailureReason.TYPE_NOT_ALLOWED, "legacy_office")
    locked = ole + "EncryptedPackage".encode("utf-16-le")
    assert _refused(locked, None) == (FailureReason.ENCRYPTED, "office_encrypted")
    xps = _plain_zip({"[Content_Types].xml": b"<Types/>", "Documents/1/Pages/1.fpage": b"<x/>"})
    assert _refused(xps, None) == (FailureReason.TYPE_NOT_ALLOWED, "ooxml_variant")


# ------------------------------------------------------------------ OOXML: bombs and code


def test_zip_bomb_by_ratio() -> None:
    bomb = _with_parts(DOCX, {"word/media/filler.bin": bytes(40 * _MIB)})
    assert len(bomb) < _MIB
    assert _refused(bomb, "a.docx") == (FailureReason.TOO_LARGE, "zip_ratio_cap")


def test_zip_bomb_by_unpacked_size() -> None:
    bomb = _with_parts(DOCX, {"word/media/filler.bin": bytes(40 * _MIB)})
    capped = replace(POLICY, max_unpacked_bytes=16 * _MIB)
    assert _refused(bomb, "a.docx", capped) == (FailureReason.TOO_LARGE, "zip_unpacked_cap")


def test_small_and_very_compressible_is_not_a_bomb() -> None:
    sparse = _with_parts(DOCX, {"word/media/filler.bin": bytes(4 * _MIB)})
    assert admit(sparse, "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE


def test_one_part_that_is_a_bomb_is_not_hidden_by_padding_around_it() -> None:
    # 2 MiB of stored padding brings the whole package to about 3:1; one part of it is 1000:1.
    padding = bytes(range(256)) * (2 * _MIB // 256)
    parts = {"word/media/padding.bin": padding, "word/media/bomb.bin": bytes(4 * _MIB)}
    hidden = _with_parts(DOCX, parts, stored=frozenset({"word/media/padding.bin"}))
    assert len(hidden) > 2 * _MIB
    low_floor = replace(POLICY, ratio_floor_bytes=_MIB)
    assert _refused(hidden, "a.docx", low_floor) == (FailureReason.TOO_LARGE, "zip_ratio_cap")
    assert admit(hidden, "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE  # under the floor


def test_too_many_parts() -> None:
    crowded = _with_parts(DOCX, {f"word/media/{n}.bin": b"x" for n in range(60)})
    capped = replace(POLICY, max_archive_entries=50)
    assert _refused(crowded, "a.docx", capped) == (FailureReason.TOO_LARGE, "zip_entry_cap")


@pytest.mark.parametrize(
    "name",
    [
        "../../evil.xml",
        "/etc/passwd",
        "C:/boot.ini",
        "word\\evil.xml",
        "..\\..\\evil.xml",
        "word/notes.xml\x00.exe",
    ],
)
def test_part_names_that_climb_out_of_the_package(name: str) -> None:
    assert _refused(_with_parts(DOCX, {name: b"<x/>"}), "a.docx") == (
        FailureReason.CORRUPT,
        "zip_unsafe_member_name",
    )


# `zipfile` turns a backslash in a part name into a slash where `os.sep` is a backslash, and
# nowhere else. Both settings are run here, so both platforms are tested on either.
@pytest.mark.parametrize("separator", ["/", "\\"])
@pytest.mark.parametrize("with_real_main_part", [True, False])
def test_backslash_in_a_part_name_is_refused_alike_on_windows_and_linux(
    separator: str, with_real_main_part: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    types = _docx_part("[Content_Types].xml")
    package = DOCX if with_real_main_part else _plain_zip({"[Content_Types].xml": types})
    payload = _with_parts(package, {"word\\document.xml": b"<w:document/>"})
    assert b"word\\document.xml" in payload
    with monkeypatch.context() as patch:
        patch.setattr(os, "sep", separator)
        with pytest.raises(IngestionError) as info:
            admit(payload, "a.docx", POLICY)
    assert (info.value.reason, info.value.detail_code) == (
        FailureReason.CORRUPT,
        "zip_unsafe_member_name",
    )


def test_vba_project_by_name() -> None:
    macro = _with_parts(DOCX, {"word/vbaProject.bin": b"\xd0\xcf\x11\xe0"})
    assert _refused(macro, "a.docx") == (FailureReason.MACROS_PRESENT, "vba_project")


def test_vba_project_renamed_is_found_by_its_declaration() -> None:
    rels = (
        b'<Relationships><Relationship Id="rId9" Type="http://schemas.microsoft.com/office/'
        b'2006/relationships/vbaProject" Target="notes.dat"/></Relationships>'
    )
    macro = _with_parts(
        DOCX, {"word/notes.dat": b"\xd0\xcf\x11\xe0", "word/_rels/document.xml.rels": rels}
    )
    assert _refused(macro, "a.docx") == (FailureReason.MACROS_PRESENT, "vba_project")


def test_macro_enabled_document_renamed_to_docx() -> None:
    with zipfile.ZipFile(io.BytesIO(DOCX)) as archive:
        types = archive.read("[Content_Types].xml")
    enabled = types.replace(
        b"wordprocessingml.document.main+xml", b"ms-word.document.macroEnabled.main+xml"
    )
    assert enabled != types
    macro = _with_parts(DOCX, {"[Content_Types].xml": enabled})
    assert _refused(macro, "a.docx") == (FailureReason.MACROS_PRESENT, "vba_project")


def test_activex_control() -> None:
    rels = (
        f'<Relationships><Relationship Id="rId7" Type="{_REL}/control" '
        f'Target="activeX/activeX1.xml"/></Relationships>'
    ).encode()
    assert _refused(_with_parts(DOCX, {"word/_rels/document.xml.rels": rels}), "a.docx") == (
        FailureReason.MACROS_PRESENT,
        "activex_control",
    )


def test_remote_template_injection() -> None:
    rels = (
        f'<Relationships><Relationship Id="rId1" Type="{_REL}/attachedTemplate" '
        f"Target=\"https://example.invalid/t.dotm\" TargetMode='External'/></Relationships>"
    ).encode()
    assert _refused(_with_parts(DOCX, {"word/_rels/settings.xml.rels": rels}), "a.docx") == (
        FailureReason.MACROS_PRESENT,
        "remote_template",
    )


def test_an_external_hyperlink_is_ordinary() -> None:
    rels = (
        f'<Relationships><Relationship Id="rId1" Type="{_REL}/hyperlink" '
        f'Target="https://example.invalid/" TargetMode="External"/></Relationships>'
    ).encode()
    linked = _with_parts(DOCX, {"word/_rels/document.xml.rels": rels})
    assert admit(linked, "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE


_TEMPLATE = f"{_REL}/attachedTemplate"
_REMOTE = "http://example.invalid/t.dotm"


def _settings(relationship: str, encoding: str = "utf-8") -> bytes:
    """The DOCX with `relationship` as the one entry of its settings relationships part."""
    rels = f"<Relationships>{relationship}</Relationships>".encode(encoding)
    return _with_parts(DOCX, {"word/_rels/settings.xml.rels": rels})


def _declaring(override: str, encoding: str = "utf-8") -> bytes:
    """The DOCX with one more `Override` in its content types, written in `encoding`."""
    types = _docx_part("[Content_Types].xml").decode()
    assert "</Types>" in types
    declared = types.replace("</Types>", f"{override}</Types>").encode(encoding)
    return _with_parts(DOCX, {"[Content_Types].xml": declared})


def _override(content_type: str) -> str:
    return f'<Override PartName="/word/notes.dat" ContentType="{content_type}"/>'


@pytest.mark.parametrize(
    "relationship",
    [
        # A `>` inside the target used to end the tag before `TargetMode` was read.
        f'<Relationship Id="r1" Target="{_REMOTE}?a>b" Type="{_TEMPLATE}" TargetMode="External"/>',
        # A tag longer than the 4,096 bytes that were read of one.
        f'<Relationship Id="r1" Target="{_REMOTE}?{"a" * 5000}" Type="{_TEMPLATE}"'
        ' TargetMode="External"/>',
        f'<p:Relationship Id="r1" Type="{_TEMPLATE}" Target="{_REMOTE}" TargetMode="External"/>',
        f'<Relationship Id="r1" Type="{_TEMPLATE}" Target="{_REMOTE}" TargetMode="Extern&#97;l"/>',
        f'<Relationship Id="r1" Type="{_REL}/attached&#x54;emplate" Target="&#104;ttp://'
        'example.invalid/t.dotm" TargetMode="External"/>',
        f"<Relationship Id='r1' Type='{_TEMPLATE}' Target='{_REMOTE}' TargetMode='External'/>",
        f'<Relationship\n Id="r1"\n Type = "{_TEMPLATE}"\n Target = "{_REMOTE}"/>',
        f'<Relationship Id="r1" Type="{_REL}/oleObject" Target="{_REMOTE}" TargetMode="External"/>',
        # A quote of the other kind inside `Id` used to open a value that ran on to the end of
        # the tag and swallowed the real `Target` (or `Type`).
        f'<Relationship Type="{_TEMPLATE}" Id="a Target=\'" Target="{_REMOTE}" X="\'"/>',
        f"<Relationship Type='{_TEMPLATE}' Id='a Target=\"' Target='{_REMOTE}' X='\"'/>",
        f'<Relationship Id="a Type=\'" Type="{_TEMPLATE}" Target="{_REMOTE}" X="\'"/>',
        # A tag that does not read as attributes to its end is judged on all of its text.
        f'<Relationship Type="{_TEMPLATE}" Target=x.dotx />',
        f'<Relationship Type="{_TEMPLATE}" Target="x.dotx"Id="r1"/>',
        f'<Relationship Type="{_TEMPLATE}" Target="x.dotx"',
        f'<Relationship Type="{_TEMPLATE}"/>',
    ],
)
def test_remote_template_however_the_relationship_is_written(relationship: str) -> None:
    assert _refused(_settings(relationship), "a.docx") == (
        FailureReason.MACROS_PRESENT,
        "remote_template",
    )


@pytest.mark.parametrize(
    "target",
    [
        "HTTPS://example.invalid/t.dotm",
        "ftp://example.invalid/t.dotm",
        " \thttp://example.invalid/t.dotm",
        "\\\\server\\share\\t.dotm",
        "//server/share/t.dotm",
        "file://server/share/t.dotm",
        "file:////server/share/t.dotm",
        "file:///\\\\server\\share\\t.dotm",
        "mhtml:https://example.invalid/x.html!x-usc:https://example.invalid/x.html",
        # Percent-encoding is undone on the way to a Windows path.
        "file:///%5C%5Cserver%5Cshare%5Ct.dotm",
        "%5c%5cserver%5cshare%5ct.dotm",
        "file:%2F%2Fserver/share/t.dotm",
        "&#92;&#92;server&#92;share&#92;t.dotm",
        "ht&#9;tp://example.invalid/t.dotm",
    ],
)
def test_template_target_that_leaves_the_machine(target: str) -> None:
    relationship = f'<Relationship Id="r1" Type="{_TEMPLATE}" Target="{target}"/>'
    assert _refused(_settings(relationship), "a.docx") == (
        FailureReason.MACROS_PRESENT,
        "remote_template",
    )


@pytest.mark.parametrize(
    "target",
    [
        "file:///C:/Users/x/Templates/Letter.dotx",
        "file:///C:\\Users\\x\\AppData\\Roaming\\Microsoft\\Templates\\Letter.dotx",
        "file://localhost/C:/Templates/Letter.dotx",
        "C:\\Templates\\Letter.dotx",
        "../Templates/Letter.dotx",
        "Letter.dotx",
        "file:///C:/Users/x/My%20Templates/100%25/Letter.dotx",
    ],
)
def test_template_attached_from_a_local_folder_is_ordinary(target: str) -> None:
    relationship = (
        f'<Relationship Id="r1" Type="{_TEMPLATE}" Target="{target}" TargetMode="External"/>'
    )
    assert admit(_settings(relationship), "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE


def test_a_hyperlink_whose_address_names_a_remote_kind_is_ordinary() -> None:
    relationship = (
        f'<Relationship Id="r1" Type="{_REL}/hyperlink" TargetMode="External"'
        ' Target="https://example.invalid/frame/oleObject/attachedTemplate"/>'
    )
    assert admit(_settings(relationship), "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE


def test_text_inside_another_attribute_is_not_a_target() -> None:
    # `Id` holds the text of a local target; the real one is remote, and is the one read.
    remote = f'<Relationship Id="Target=\'x.dotx\'" Type="{_TEMPLATE}" Target="{_REMOTE}"/>'
    assert _refused(_settings(remote), "a.docx") == (
        FailureReason.MACROS_PRESENT,
        "remote_template",
    )
    # And the other way round: the text of a remote target in `Id` is not a finding.
    local = f'<Relationship Id="Target=\'{_REMOTE}\'" Type="{_TEMPLATE}" Target="x.dotx"/>'
    assert admit(_settings(local), "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be", "utf-32"])
def test_declarations_in_another_unicode_encoding_are_still_read(encoding: str) -> None:
    macro = _declaring(_override("application/vnd.ms-office.vbaProject"), encoding)
    assert _refused(macro, "a.docx") == (FailureReason.MACROS_PRESENT, "vba_project")
    relationship = f'<Relationship Id="r1" Type="{_TEMPLATE}" Target="{_REMOTE}"/>'
    assert _refused(_settings(relationship, encoding), "a.docx") == (
        FailureReason.MACROS_PRESENT,
        "remote_template",
    )


def test_vba_project_declared_with_a_character_reference() -> None:
    macro = _declaring(_override("application/vnd.ms-office.vbaP&#114;oject"))
    assert _refused(macro, "a.docx") == (FailureReason.MACROS_PRESENT, "vba_project")
    padded = _declaring(_override(f"application/vnd.ms-office.vbaP&#{'0' * 5000}114;oject"))
    assert _refused(padded, "a.docx") == (FailureReason.MACROS_PRESENT, "vba_project")


def test_content_types_part_is_found_whatever_its_case() -> None:
    types = _docx_part("[Content_Types].xml").decode()
    shouted = types.replace("</Types>", _override("application/vnd.ms-office.vbaProject"))
    macro = _with_parts(DOCX, {"[CONTENT_TYPES].XML": shouted.encode()})
    assert _refused(macro, "a.docx") == (FailureReason.MACROS_PRESENT, "vba_project")


@pytest.mark.parametrize(
    "package",
    [
        _declaring(_override("application/vnd.ms-excel.macrosheet+xml")),
        _declaring(_override("application/vnd.ms-excel.intlMacrosheet+xml")),
        _declaring(
            _override("application/vnd.openxmlformats-officedocument.spreadsheetml.dialogsheet+xml")
        ),
        _settings(
            '<Relationship Id="r9" Type="http://schemas.microsoft.com/office/2006/'
            'relationships/xlMacrosheet" Target="m.xml"/>'
        ),
        _with_parts(DOCX, {"xl/macrosheets/sheet1.xml": b"<xm:macrosheet/>"}),
        _with_parts(DOCX, {"XL/Macrosheets/Sheet1.xml": b"<xm:macrosheet/>"}),
    ],
)
def test_excel_4_macro_sheet(package: bytes) -> None:
    assert _refused(package, "a.docx") == (FailureReason.MACROS_PRESENT, "xlm_macro_sheet")


@pytest.mark.parametrize(
    "declaration",
    [
        # Encodings in which ASCII is spelt differently: `+AHY-baProject` would be `vbaProject`.
        b'<?xml version="1.0" encoding="UTF-7"?><Types/>',
        b"<?xml version='1.0' encoding = 'cp037' ?><Types/>",
        b"\x4c\x6f\xa7\x94\x93",  # `<?xml` in EBCDIC
        b" \x00<\x00T\x00y\x00p\x00e\x00s\x00/\x00>\x00",  # UTF-16 behind a space
        b'<!DOCTYPE Types [<!ENTITY v "vbaProject">]><Types/>',
        b'<?xml version="1.0" encoding="UTF-8"',  # a declaration that never ends
    ],
)
def test_declaration_part_that_cannot_be_read_fails_closed(declaration: bytes) -> None:
    package = _with_parts(DOCX, {"[Content_Types].xml": declaration})
    assert _refused(package, "a.docx") == (FailureReason.CORRUPT, "ooxml_declaration_unreadable")


def test_ordinary_declaration_headers_are_read() -> None:
    types = _docx_part("[Content_Types].xml")
    for prolog in (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
        b"\xef\xbb\xbf<?xml version='1.0' encoding='utf-8'?>",
        b'<?xml version="1.0" encoding="ISO-8859-1"?>',
        b"<?xml version='1.0'?>\n",
    ):
        package = _with_parts(DOCX, {"[Content_Types].xml": prolog + types})
        assert admit(package, "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE
    empty = _with_parts(DOCX, {"word/_rels/settings.xml.rels": b""})
    assert admit(empty, "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE


def _hyperlinks(count: int) -> bytes:
    links = "".join(
        f'<Relationship Id="rId{n}" Type="{_REL}/hyperlink" TargetMode="External"'
        f' Target="https://example.invalid/consumer/bills/2024/{n:08d}"/>'
        for n in range(count)
    )
    return f"<Relationships>{links}</Relationships>".encode()


def test_a_long_relationships_part_is_read_whole() -> None:
    rels = _hyperlinks(8000)
    assert len(rels) > _MIB
    linked = _with_parts(DOCX, {"word/_rels/document.xml.rels": rels})
    assert admit(linked, "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE
    template = f'<Relationship Id="r1" Type="{_TEMPLATE}" Target="{_REMOTE}"/></Relationships>'
    late = _with_parts(
        DOCX, {"word/_rels/document.xml.rels": rels.replace(b"</Relationships>", template.encode())}
    )
    assert _refused(late, "a.docx") == (FailureReason.MACROS_PRESENT, "remote_template")


@pytest.mark.parametrize("cap", ["_MAX_PART_READ", "_MAX_DECLARATION_BYTES"])
def test_declaration_parts_are_still_read_under_a_cap(
    cap: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(intake, cap, 4096)
    linked = _with_parts(DOCX, {"word/_rels/document.xml.rels": _hyperlinks(100)})
    assert _refused(linked, "a.docx") == (FailureReason.TOO_LARGE, "zip_declaration_cap")


@pytest.mark.parametrize(
    "unit",
    [
        b"<Relationship ",
        b'<Relationship Type="',
        b"<Relationship Target = ",
        b"&#97;",
        b"<",
        b"<" + b"a" * 200,
    ],
)
def test_hostile_declaration_part_is_read_in_linear_time(unit: bytes) -> None:
    rels = b"<Relationships>" + unit * (8 * _MIB // len(unit))
    package = _with_parts(DOCX, {"word/_rels/document.xml.rels": rels})
    started = time.perf_counter()
    with contextlib.suppress(IngestionError):
        admit(package, "a.docx", POLICY)
    assert time.perf_counter() - started < 5


def test_active_content_checks_can_be_turned_off_by_policy() -> None:
    macro = _with_parts(DOCX, {"word/vbaProject.bin": b"\xd0\xcf\x11\xe0"})
    lenient = replace(POLICY, refuse_active_content=False)
    assert admit(macro, "a.docx", lenient).media_type == DOCX_MEDIA_TYPE


def test_encrypted_zip_member() -> None:
    out = bytearray(DOCX)
    # Set the "encrypted" bit in the first central-directory header's general-purpose flags.
    at = out.find(b"PK\x01\x02")
    out[at + 8] |= 0x01
    assert _refused(bytes(out), "a.docx") == (FailureReason.ENCRYPTED, "office_encrypted")


_RELS_PART = "word/_rels/document.xml.rels"


def _broken_part(method: int, offset: int) -> bytes:
    """The DOCX with its relationships part packed by `method` and one packed byte flipped."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(DOCX)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            if info.filename != _RELS_PART:
                target.writestr(info, source.read(info))
        target.writestr(zipfile.ZipInfo(_RELS_PART), _hyperlinks(40), compress_type=method)
    package = bytearray(out.getvalue())
    data = package.find(_RELS_PART.encode()) + len(_RELS_PART)  # the local header has no extra
    package[data + offset] ^= 0xFF
    return bytes(package)


def _moved_directory(package: bytes) -> bytes:
    """`package` with the directory said to start 16 bytes later: every part offset goes wrong."""
    out = bytearray(package)
    end = out.rfind(b"PK\x05\x06")
    (start,) = struct.unpack_from("<I", out, end + 16)
    struct.pack_into("<I", out, end + 16, start + 16)
    return bytes(out)


@pytest.mark.parametrize(
    "package",
    [
        _moved_directory(DOCX),  # `ValueError`: a seek before the start of the file
        _broken_part(zipfile.ZIP_BZIP2, 4),  # `OSError` from bz2
        _broken_part(zipfile.ZIP_LZMA, 12),  # `lzma.LZMAError`
    ],
)
def test_part_that_cannot_be_read_is_a_typed_refusal(package: bytes) -> None:
    # Each of these used to leave `admit` as the library's own exception.
    with pytest.raises(IngestionError) as info:
        admit(package, "a.docx", POLICY)
    assert (info.value.reason, info.value.detail_code) == (FailureReason.CORRUPT, "zip_unreadable")
    assert info.value.__cause__ is None
    assert info.value.__context__ is None


def test_the_broken_parts_are_broken_only_where_they_were_flipped() -> None:
    assert bz2.decompress(bz2.compress(b"x")) == b"x"
    assert lzma.decompress(lzma.compress(b"x")) == b"x"
    for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
        whole = bytearray(_broken_part(method, 4))
        data = whole.find(_RELS_PART.encode()) + len(_RELS_PART)
        whole[data + 4] ^= 0xFF
        assert admit(bytes(whole), "a.docx", POLICY).media_type == DOCX_MEDIA_TYPE


def test_directory_that_asks_for_a_newer_zip_is_an_archive_not_a_crash() -> None:
    # `zipfile` raises NotImplementedError for a "version needed" above 6.3.
    package = bytearray(DOCX)
    struct.pack_into("<H", package, package.find(b"PK\x01\x02") + 6, 64)
    with pytest.raises(IngestionError) as info:
        admit(bytes(package), "a.docx", POLICY)
    assert (info.value.reason, info.value.detail_code) == (
        FailureReason.ARCHIVE_NOT_SUPPORTED,
        "archive",
    )
    assert info.value.__context__ is None


def test_xlsx_is_recognised_by_its_main_part() -> None:
    xlsx = _plain_zip({"[Content_Types].xml": b"<Types/>", "xl/workbook.xml": b"<workbook/>"})
    assert admit(xlsx, "a.xlsx", POLICY).media_type == XLSX_MEDIA_TYPE


# ------------------------------------------------------------------ PDF: locked and active


def test_encrypted_pdf() -> None:
    locked = _pdf_with(b"\ntrailer\n<< /Encrypt 9 0 R >>")
    assert _refused(locked, "a.pdf") == (FailureReason.ENCRYPTED, "pdf_encrypted")


def test_knowledge_policy_leaves_owner_only_encryption_to_the_extractor() -> None:
    locked = _pdf_with(b"\ntrailer\n<< /Encrypt 9 0 R >>")
    lenient = replace(POLICY, refuse_pdf_encryption=False)
    assert admit(locked, "a.pdf", lenient).media_type == PDF_MEDIA_TYPE


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        (b"\n9 0 obj\n<< /S /JavaScript /JS (app.alert\\(1\\)) >>\nendobj", "pdf_javascript"),
        (b"\n9 0 obj\n<< /S /J#61vaScript /JS (x) >>\nendobj", "pdf_javascript"),
        (b"\n9 0 obj\n<< /S /Rendition /JS (x) >>\nendobj", "pdf_javascript"),
        (b"\n9 0 obj\n<< /S /Launch /F (cmd.exe) >>\nendobj", "pdf_launch_action"),
        (b"\n9 0 obj\n<< /Type /EmbeddedFile /Length 0 >>\nendobj", "pdf_embedded_file"),
        (b"\n9 0 obj\n<< /Names << /EmbeddedFiles 3 0 R >> >>\nendobj", "pdf_embedded_file"),
        (b"\n9 0 obj\n<< /Type /RichMedia >>\nendobj", "pdf_rich_media"),
    ],
)
def test_pdf_active_content(body: bytes, detail: str) -> None:
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == (FailureReason.MACROS_PRESENT, detail)


def test_javascript_hidden_in_a_compressed_object_stream() -> None:
    packed = zlib.compress(b"9 0 << /S /JavaScript /JS (app.alert\\(1\\)) >>")
    body = (
        b"\n8 0 obj\n<< /Type /ObjStm /N 1 /First 4 /Filter /FlateDecode /Length "
        + str(len(packed)).encode()
        + b" >>\nstream\n"
        + packed
        + b"\nendstream\nendobj"
    )
    assert b"JavaScript" not in body
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == (
        FailureReason.MACROS_PRESENT,
        "pdf_javascript",
    )


def test_object_stream_that_cannot_be_read_fails_closed() -> None:
    for filters, data in ((b"/LZWDecode", b"\x80\x0b\x60"), (b"/FlateDecode", b"not zlib")):
        body = (
            b"\n8 0 obj\n<< /Type /ObjStm /N 1 /First 4 /Filter "
            + filters
            + b" >>\nstream\n"
            + data
            + b"\nendstream\nendobj"
        )
        assert _refused(_pdf_with(body_extra=body), "a.pdf") == (
            FailureReason.TYPE_NOT_ALLOWED,
            "pdf_unscannable",
        )


def test_short_name_inside_stream_data_is_not_a_finding() -> None:
    # `/JS ` inside binary stream data is chance, not an action: nothing declares JavaScript.
    data = b"\x01\x02/JS \x03\x04\x05\x06\x07\x08"
    body = b"\n8 0 obj\n<< /Length 12 >>\nstream\n" + data + b"\nendstream\nendobj"
    assert admit(_pdf_with(body_extra=body), "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE


def test_a_name_that_only_starts_like_a_blocked_one_passes() -> None:
    body = b"\n9 0 obj\n<< /JSON 1 /Launcher 2 /EncryptedNote 3 >>\nendobj"
    assert admit(_pdf_with(body_extra=body), "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE


# ------------------------------------------------------------------ PDF: object streams

_SCRIPT = b"9 0 << /S /JavaScript /JS (app.alert\\(1\\)) >>"
_OBJSTM = b"/Type /ObjStm /N 1 /First 4 /Filter /FlateDecode"
_UNTYPED = b"/N 1 /First 4 /Filter /FlateDecode"  # a reader finds it through the xref
_JAVASCRIPT = (FailureReason.MACROS_PRESENT, "pdf_javascript")
_UNSCANNABLE = (FailureReason.TYPE_NOT_ALLOWED, "pdf_unscannable")


def _stream_object(dictionary: bytes, data: bytes, keyword: bytes = b"\nstream\n") -> bytes:
    """An object to splice into a PDF: `dictionary`, then `data` as its stream."""
    return b"\n8 0 obj\n<< " + dictionary + b" >>" + keyword + data + b"\nendstream\nendobj"


def _object_stream(content: bytes = _SCRIPT, dictionary: bytes = _OBJSTM) -> bytes:
    """An object stream holding `content`, deflated, under `dictionary`."""
    return _stream_object(dictionary, zlib.compress(content))


@pytest.mark.parametrize(
    "dictionary",
    [
        _OBJSTM,
        _UNTYPED,
        b"/Type /O#62jStm /N 1 /First 4 /Filter /FlateDecode",
        b"/Type /ObjStm /N 1 /First 4 /Filter [ /FlateDecode ]",
        b"/Type/ObjStm/N 1/First 4/Filter/Fl",
        # 9,000 bytes between the type and the keyword: more than the window once searched.
        b"/Type /ObjStm /N 1 /First 4 /Filter /FlateDecode /Pad (" + b"A" * 9000 + b")",
        # The text of an object header inside the dictionary, in a string and in a comment. It
        # used to cut the dictionary there, losing the filter or the keys that make the type.
        b"/Filter /FlateDecode /X (1 0 obj) /Type /ObjStm /N 1 /First 4",
        b"/Type /ObjStm /N 1 /First 4 /X (1 0 obj) /Filter /FlateDecode",
        b"/N 1 /First 4 /X (1 0 obj <<) /Filter /FlateDecode",
        b"/N 1 /First 4 % >> 1 0 obj <<\n /Filter /FlateDecode",
        b"/Filter /FlateDecode % >> 1 0 obj <<\n /N 1 /First 4",
    ],
)
def test_script_in_an_object_stream_is_found_however_its_dictionary_is_written(
    dictionary: bytes,
) -> None:
    body = _object_stream(dictionary=dictionary)
    assert b"JavaScript" not in body
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _JAVASCRIPT


@pytest.mark.parametrize(
    "dictionary",
    [
        b"/Type /ObjStm /N 1 /First 4 /Filter 9 0 R",  # the filter given by reference
        b"/Type /ObjStm /N 1 /First 4",  # no filter named: the data is taken as it stands
        b"/N 1 /First 4 /Filter [/ASCIIHexDecode /FlateDecode]",
        b"/N 1 /First 4 /Filter /FlateDecode /Filter /FlateDecode",
        b"/N 1 /First 4 /Filter /Fl#61teDecode",
        b"/Type /ObjStm /N 1 /First 4 /Filter /FlateDecode /DecodeParms << /Predictor 12 >>",
        b"/N 1 /First 4 /Filter /FlateDecode /DP << /Predictor 12 >>",
        b"/N 1 /First 4 /Filter /FlateDecode /F /ASCIIHexDecode",
        # More dictionary than any object stream has.
        b"/N 1 /First 4 /Filter /FlateDecode /Pad (" + b"A" * (_MIB + 1) + b")",
        # A header in a string with `<<` and `>>` balanced around it: the string's own `)` is
        # then in a dictionary that never opened it.
        b"/N 1 /First 4 /X (>> 1 0 obj <<) /Filter /FlateDecode",
        b"/N 1 /First 4 /X (>> 1 0 obj << \\() /Filter /FlateDecode",
    ],
)
def test_object_stream_that_is_not_plain_flate_fails_closed(dictionary: bytes) -> None:
    body = _object_stream(dictionary=dictionary)
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _UNSCANNABLE


def test_object_stream_cut_short_by_the_word_endstream_fails_closed() -> None:
    # A stored deflate block holds its bytes as they are, so it can hold `endstream`. The data
    # was cut there, and what inflated cleanly up to that point was taken for all of it.
    lure = b"9 0 % endstream \n"
    script = b"<< /S /JavaScript /JS (app.alert\\(1\\)) >>" * 3
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    stored = b"\x00" + struct.pack("<HH", len(lure), len(lure) ^ 0xFFFF) + lure
    packed = (
        b"\x78\x9c"
        + stored
        + raw.compress(script)
        + raw.flush()
        + struct.pack(">I", zlib.adler32(lure + script))
    )
    assert zlib.decompress(packed) == lure + script
    assert b"endstream" in packed
    assert b"JavaScript" not in packed
    body = _stream_object(_OBJSTM, packed)
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _UNSCANNABLE


def test_object_stream_type_that_no_stream_read_accounts_for_fails_closed() -> None:
    # `stream` with a space before the line end: some readers take it, this scan does not, so
    # the `/ObjStm` in front of it belongs to nothing that was inflated.
    body = _stream_object(_OBJSTM, zlib.compress(_SCRIPT), keyword=b"\nstream \n")
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _UNSCANNABLE


@pytest.mark.parametrize(
    "keyword", [b"\nstream \n", b"\nstream\t\r\n", b"\nstream x\n", b"stream "]
)
def test_untyped_object_stream_behind_a_loose_stream_keyword_fails_closed(keyword: bytes) -> None:
    # Readers that take any `stream` as the keyword start the data there. With no `/Type` to
    # count, nothing used to notice that this object stream was never read.
    body = _stream_object(_UNTYPED, zlib.compress(_SCRIPT), keyword=keyword)
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _UNSCANNABLE


@pytest.mark.parametrize(
    "dictionary",
    [
        # `stream` at a line end and `endstream` are not the keywords when they are a name or
        # sit in a comment or a string, all of which a dictionary may hold. Each of these used
        # to cut the dictionary in two, with `/N` on one side and `/First` on the other.
        b"/N 1 /Kind /stream\n /First 4 /Filter /FlateDecode",
        b"/N 1 /Flow /Upstream\n /First 4 /Filter /FlateDecode",
        b"/N 1 % one stream\n /First 4 /Filter /FlateDecode",
        b"/N 1 /A /stream\n /B /endstream /First 4 /Filter /FlateDecode",
        b"/N 1 % stream\n % endstream\n /First 4 /Filter /FlateDecode",
        b"/N 1 /A (x\nstream\nendstream) /First 4 /Filter /FlateDecode",
        # A header after the comment's own `endstream` is still in the comment.
        b"/N 1 % stream\n % endstream 1 0 obj\n /First 4 /Filter /FlateDecode",
        b"/N 1 /A /stream\n % endstream >> 1 0 obj <<\n /First 4 /Filter /FlateDecode",
    ],
)
def test_stream_words_inside_the_dictionary_do_not_split_it(dictionary: bytes) -> None:
    body = _object_stream(dictionary=dictionary)
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _JAVASCRIPT


@pytest.mark.parametrize(
    "dictionary",
    [
        # A header and a `stream` inside a string, and the string closed where the text was
        # taken for stream data: the `)` used to go unseen.
        b"/N 1 /X (>> 1 0 obj <<\nstream\n) /Y /endstream /First 4 /Filter /FlateDecode",
        # The dictionary is whole before the false keyword, so the data is read from there.
        b"/N 1 /First 4 /Filter /FlateDecode /A /stream\n /B 1",
        b"/Type /ObjStm /N 1 % stream\n /First 4 /Filter /FlateDecode",
    ],
)
def test_object_stream_whose_text_cannot_be_followed_fails_closed(dictionary: bytes) -> None:
    body = _object_stream(dictionary=dictionary)
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _UNSCANNABLE


def test_second_stream_keyword_inside_an_object_stream_fails_closed() -> None:
    # Level 0 stores the bytes as they are, so the data itself holds `stream` and a line end.
    packed = zlib.compress(b"9 0 << >>\nstream\n", 0)
    assert b"\nstream\n" in packed
    body = _stream_object(_OBJSTM, packed)
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _UNSCANNABLE


_PHOTO = (
    b"\n7 0 obj\n<< /Filter /DCTDecode /Length 4 >>\nstream\n\xff\xd8\xff\xd9\nendstream\nendobj"
)


@pytest.mark.parametrize(
    "body",
    [
        b"\n9 0 obj\n<< /Title (Upstream and downstream stream gauges) >>\nendobj",
        b"\n9 0 obj\n<< /Title (Main stream) /First 5 0 R /Last 6 0 R /Count 2 >>\nendobj",
        # `/N` in an annotation and `/First` in an outline are two objects, not one stream.
        b"\n9 0 obj\n<< /AP << /N 7 0 R >> /Contents (stream of notes) >>\nendobj"
        b"\n10 0 obj\n<< /Title (the stream) /First 5 0 R >>\nendobj" + _PHOTO,
        # An unbalanced `<<` in a string once kept every later header from counting, so
        # these three objects and the photograph after them were read as one object stream.
        b"\n9 0 obj\n<< /Title (a << b) /First 5 0 R >>\nendobj"
        b"\n10 0 obj\n<< /AP << /N 7 0 R >> /F 4 >>\nendobj" + _PHOTO,
        _stream_object(b"/Type /Metadata /Subtype /XML", b"<x>a stream :) (c) /N /First</x>"),
        _stream_object(b"/Length 34", b"BT (the main stream of supply) Tj ET"),
        _stream_object(b"/N 3 /Alternate /DeviceRGB", b"an ICC profile \\ ) ("),
        _stream_object(
            b"/Type /XRef /Size 9 /W [1 2 1] /Filter /FlateDecode"
            b" /DecodeParms << /Columns 4 /Predictor 12 >>",
            zlib.compress(bytes(8)),
        ),
    ],
)
def test_honest_objects_are_not_taken_for_object_streams(body: bytes) -> None:
    assert admit(_pdf_with(body_extra=body), "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE


def test_object_stream_inside_the_data_of_another_stream_is_read() -> None:
    # The cross-reference table can point anywhere, also into the middle of a stream's data.
    inner = _object_stream(dictionary=_UNTYPED)
    body = b"\n7 0 obj\n<< /Length %d >>\nstream" % len(inner) + inner + b"\nendstream\nendobj"
    assert _refused(_pdf_with(body_extra=body), "a.pdf") == _JAVASCRIPT


def test_object_streams_of_a_very_large_pdf_are_read() -> None:
    # 35 MiB of object streams: over the old 32 MiB budget, and many pieces of inflated data.
    references = b"9 0 << /K [" + b" 12 0 R" * (5 * _MIB) + b"] >>"
    assert len(references) > 32 * _MIB
    large = _pdf_with(body_extra=_object_stream(references))
    assert admit(large, "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE
    scripted = _pdf_with(body_extra=_object_stream(references + _SCRIPT))
    assert _refused(scripted, "a.pdf") == _JAVASCRIPT


@pytest.mark.parametrize("before", [0, 1, 5, 11, 16, 24, 1100])
def test_name_across_two_inflated_pieces_is_found(before: int) -> None:
    # Object streams are inflated and searched 1 MiB at a time; the name sits on the seam.
    content = b" " * (_MIB - before) + b"<< /S /J#61vaScript /JS    (x) >>"
    assert _refused(_pdf_with(body_extra=_object_stream(content)), "a.pdf") == _JAVASCRIPT


def test_object_stream_bomb_stops_at_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    bomb = _pdf_with(body_extra=_object_stream(bytes(2 * _MIB)))
    assert admit(bomb, "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE
    monkeypatch.setattr(intake, "_PDF_MAX_INFLATED", _MIB)
    assert _refused(bomb, "a.pdf") == _UNSCANNABLE


def test_more_object_streams_than_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    three = _pdf_with(body_extra=_object_stream(b"9 0 << >>") * 3)
    assert admit(three, "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE
    monkeypatch.setattr(intake, "_PDF_MAX_OBJECT_STREAMS", 2)
    assert _refused(three, "a.pdf") == _UNSCANNABLE


def test_knowledge_policy_does_not_read_the_object_streams_of_an_encrypted_pdf() -> None:
    # Encrypted object streams are ciphertext: they never inflate, and that is not a reason to
    # refuse a file the profile was told to admit.
    trailer = b"\ntrailer\n<< /Encrypt 9 0 R >>"
    locked = _pdf_with(trailer, _stream_object(_OBJSTM, bytes(range(256))))
    lenient = replace(POLICY, refuse_pdf_encryption=False)
    assert admit(locked, "a.pdf", lenient).media_type == PDF_MEDIA_TYPE
    assert _refused(locked, "a.pdf") == (FailureReason.ENCRYPTED, "pdf_encrypted")
    # The names outside streams are still searched.
    scripted = _pdf_with(trailer, b"\n9 0 obj\n<< /S /JavaScript /JS (x) >>\nendobj")
    assert _refused(scripted, "a.pdf", lenient) == _JAVASCRIPT
    # And the same stream in a file that is not encrypted is still unreadable.
    assert _refused(_pdf_with(body_extra=_stream_object(_OBJSTM, bytes(range(256)))), "a.pdf") == (
        _UNSCANNABLE
    )


# ------------------------------------------------------------------ PDF: names and their values


@pytest.mark.parametrize(
    "dictionary",
    [
        b"<< /Title (Intro to HTML/JavaScript) >>",
        b"<< /Title (Intro to HTML/J#61vaScript) >>",
        b"<< /S /URI /URI (https://example.invalid/JS/a.html) >>",
        b"<< /T (CSS/JS) /Subject (about /JS and /XFA ) /Keywords (PDF/XFA) >>",
        b"<< /JSON 9 0 R /XFAResources [1] /JavaScripts (x) >>",
    ],
)
def test_names_that_are_text_in_a_string_are_not_findings(dictionary: bytes) -> None:
    plain = _pdf_with(body_extra=b"\n9 0 obj\n" + dictionary + b"\nendobj")
    assert admit(plain, "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE
    packed = _pdf_with(body_extra=_object_stream(b"9 0 " + dictionary))
    assert admit(packed, "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE


@pytest.mark.parametrize("name", [b"/JS", b"/J#53"])
@pytest.mark.parametrize(
    "value",
    [
        b"(x)",
        b" (x)",
        b"<78>",
        b" 9 0 R",
        b"\n% a note (see below)\n   (x)",
        b" 9 % split\n 0\nR",
        b" " * 300 + b"(x)",  # more white space than is read: taken as a value
        b" 12",  # the data ends before the reference does
    ],
)
def test_js_with_a_value_after_it_is_a_finding(name: bytes, value: bytes) -> None:
    # No `/S /JavaScript` beside it: the short name with a value has to be enough.
    dictionary = b"<< /S /Named " + name + value
    plain = _pdf_with(body_extra=b"\n9 0 obj\n" + dictionary + b" >>\nendobj")
    packed = _pdf_with(body_extra=_object_stream(b"9 0 " + dictionary))
    if not value.endswith(b"12"):
        assert _refused(plain, "a.pdf") == _JAVASCRIPT
    assert _refused(packed, "a.pdf") == _JAVASCRIPT


@pytest.mark.parametrize(
    "body",
    [
        b"\n9 0 obj\n<< /AcroForm << /XFA 3 0 R >> >>\nendobj",
        b"\n9 0 obj\n<< /XFA[(template) 3 0 R (datasets) 4 0 R] >>\nendobj",
        b"\n9 0 obj\n<< /X#46A\n3 0 R >>\nendobj",
        _object_stream(b"9 0 << /Fields [] /XFA 3 0 R >>"),
        # Behind a `stream` keyword that is only text in a string: looked for there too.
        b"\n9 0 obj\n<< /T (a\nstream\n) /XFA 3 0 R >>\nendobj",
    ],
)
def test_xfa_form(body: bytes) -> None:
    refusal = _refused(_pdf_with(body_extra=body), "a.pdf")
    assert refusal == (FailureReason.MACROS_PRESENT, "pdf_xfa")


def test_names_that_are_not_active_content_never_leave_the_regex_engine() -> None:
    # An object stream may inflate to a quarter of a gigabyte of these. Each used to cost a
    # Python call (20 s for 240 MiB of `/J#54 `); now one search passes over all of them.
    quiet = b"/JS/ /JS and /J#53x /JavaScript) /J#61vaScript) /XFA (x) /a#41 /J#54 /Launcher /JSON "
    patterns = vars(intake)
    any_active = cast("re.Pattern[bytes]", patterns["_PDF_ANY_ACTIVE"])
    assert any_active.search(quiet * 3) is None
    for pattern in cast("dict[bytes, re.Pattern[bytes]]", patterns["_PDF_ACTIVE"]).values():
        assert pattern.search(quiet * 3) is None
    assert any_active.search(quiet + b"/J#53 (x)") is not None
    assert any_active.search(quiet + b"/#58#46#41[") is not None


def _unbounded(pattern: bytes) -> bool:
    """Whether a regex has a quantifier with no upper bound: `*`, `+` or `{n,}`."""
    bare = re.sub(rb"\\.|\[(?:\\.|[^\]\\])*\]", b"", pattern)  # no escapes, no character classes
    return re.search(rb"\*|(?<![}?])\+|\{\d+,\}", bare) is not None


def test_every_pdf_pattern_has_bounded_quantifiers() -> None:
    # Timing-free: a bounded quantifier costs a constant per byte whatever the bytes are, so
    # no input can make a scan quadratic. `\d+\s+\d+\s+obj` did, on a long run of digits.
    patterns: list[bytes] = []
    for name, value in vars(intake).items():
        if not name.startswith("_PDF_"):
            continue
        values = cast("dict[bytes, object]", value).values() if isinstance(value, dict) else [value]
        for candidate in values:
            if isinstance(candidate, re.Pattern):
                patterns.append(cast("re.Pattern[bytes]", candidate).pattern)
    assert len(patterns) >= 8
    assert not [pattern for pattern in patterns if _unbounded(pattern)]
    assert _unbounded(rb"\d+\s+\d+\s+obj\b")
    assert _unbounded(rb"a{2,}")
    assert _unbounded(rb"(?:ab)*+")
    assert not _unbounded(rb"[*+]\+\*a{1,8}+b?+")


@pytest.mark.parametrize(
    "unit",
    [
        b"1" * 8192 + b" stream\nendstream\n",  # 5.9 s for 256 KiB before
        b"1" * 8192 + b"/Type /Font stream\nendstream\n",
        b"1" * 8192 + b" 0 obj\n",
        b"1 0 obj ",
        b"1 0 obj\n<< >>\nstream\nendstream\n",
        b"1 0 obj\n(()\nstream\n",
        b"/JS %",
        b"/J#53" + b" " * 300,
        b"/XFAx",
        b"/" + b"a" * 127 + b"#",
        b"/a#41",  # 3.1 s for 8 MiB before
        b"/JS/",
        b"/JavaScript)",
        b"stream ",
        b"stream\n",
        b"/N 1 stream\n",
        b"1 0 obj\n(\nstream\nendstream\nendobj\n",
        b"1 0 obj\n<< /N 1 /First 2 >> stream endobj\n",
    ],
)
def test_hostile_pdf_is_scanned_in_linear_time(unit: bytes) -> None:
    payload = b"%PDF-1.7\n" + unit * (2 * _MIB // len(unit))
    started = time.perf_counter()
    with contextlib.suppress(IngestionError):
        admit(payload, "a.pdf", POLICY)
    assert time.perf_counter() - started < 5


_ENCRYPTION_ALLOWED = replace(POLICY, refuse_pdf_encryption=False)


def test_a_file_that_only_claims_to_be_encrypted_hides_nothing() -> None:
    ciphertext = _stream_object(_OBJSTM, b"\x93ciphertext" * 9)
    for claim in (b"\n% /Encrypt", b"\n/Encrypt 7 0 R"):
        for streams in (_object_stream(), ciphertext + _object_stream()):
            claimed = _pdf_with(claim, streams)
            assert _refused(claimed, "a.pdf", _ENCRYPTION_ALLOWED) == _JAVASCRIPT
    honest = _pdf_with(b"\n/Encrypt 7 0 R", _object_stream(b"5 0 << /Type /Page >>"))
    assert admit(honest, "a.pdf", _ENCRYPTION_ALLOWED).media_type == PDF_MEDIA_TYPE


def test_claiming_encryption_does_not_lift_the_inflating_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intake, "_PDF_MAX_INFLATED", 10_000)
    # Broken at its end, so each stream inflates and then fails: the work still counts.
    broken = zlib.compress(bytes(6_000))[:-4] + b"zzzz"
    bomb = _pdf_with(b"\n/Encrypt 7 0 R", _stream_object(_OBJSTM, broken) * 2)
    assert _refused(bomb, "a.pdf", _ENCRYPTION_ALLOWED) == _UNSCANNABLE


def test_a_second_deflate_stream_behind_the_first_fails_closed() -> None:
    # A reader stops at the end of the first or goes on to the second; which, nobody says.
    data = zlib.compress(b"5 0 << /Type /Page >>")
    for gap in (b"", b"\r\n"):
        hidden = _stream_object(_OBJSTM, data + gap + zlib.compress(_SCRIPT))
        assert _refused(_pdf_with(body_extra=hidden), "a.pdf") == _UNSCANNABLE
    for tail in (b"\n", b"\x00" * 40, b"stray bytes"):
        padded = _pdf_with(body_extra=_stream_object(_OBJSTM, data + tail))
        assert admit(padded, "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE


def test_limits_the_module_docstring_states_are_still_the_limits() -> None:
    # Not wanted behaviour: a record of it. When one of these changes, change the docstring.
    # 1. A reader that skips stray tokens in a dictionary sees one object stream here (`/N`,
    #    `/First`, Flate). The gate sees a header on its own line, and so two objects.
    stray = _object_stream(dictionary=b"/N 1 % >>\n1 0 obj % <<\n /First 4 /Filter /FlateDecode")
    assert admit(_pdf_with(body_extra=stray), "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE
    # 2. A profile that admits encrypted PDFs passes over an object stream that does not
    #    inflate in a file with `/Encrypt` in it: it is taken for ciphertext.
    unread = _stream_object(_OBJSTM, b"\x93ciphertext" * 9)
    claimed = _pdf_with(b"\n/Encrypt 7 0 R", unread)
    assert admit(claimed, "a.pdf", _ENCRYPTION_ALLOWED).media_type == PDF_MEDIA_TYPE
    assert _refused(claimed, "a.pdf") == (FailureReason.ENCRYPTED, "pdf_encrypted")
    assert _refused(_pdf_with(body_extra=unread), "a.pdf", _ENCRYPTION_ALLOWED) == _UNSCANNABLE
    # 3. Names are matched as bytes, so these two titles are refused.
    for title in (b"(HTML/JavaScript basics)", b"(see CSS/JS (minified))"):
        titled = _pdf_with(body_extra=b"\n9 0 obj\n<< /Title " + title + b" >>\nendobj")
        assert _refused(titled, "a.pdf") == _JAVASCRIPT


# ------------------------------------------------------------------ images


def test_image_pixel_bomb() -> None:
    assert _refused(_png(60_000, 60_000), "a.png") == (FailureReason.TOO_LARGE, "image_pixel_cap")
    assert _refused(_jpeg(60_000, 60_000), "a.jpg") == (FailureReason.TOO_LARGE, "image_pixel_cap")


def test_image_with_no_readable_header() -> None:
    assert _refused(b"\x89PNG\r\n\x1a\n" + bytes(40), "a.png") == (
        FailureReason.CORRUPT,
        "image_header",
    )
    assert _refused(b"\xff\xd8\xff\xd9", "a.jpg") == (FailureReason.CORRUPT, "image_header")
    assert _refused(_png(0, 10), "a.png") == (FailureReason.CORRUPT, "image_header")


# ------------------------------------------------------------------ policy and page limit


def test_page_limit() -> None:
    check_page_limit(50, POLICY)
    check_page_limit(None, POLICY)
    check_page_limit(10_000, replace(POLICY, max_pages=None))
    with pytest.raises(IngestionError) as info:
        check_page_limit(51, POLICY)
    assert info.value.reason is FailureReason.TOO_MANY_PAGES
    assert info.value.detail_code == "page_cap_exceeded"


def test_policy_refuses_a_type_with_no_known_extension() -> None:
    with pytest.raises(ValueError, match="no known extensions"):
        IntakePolicy(allowed_media_types=frozenset({"application/x-msdownload"}), max_bytes=1)


@pytest.mark.parametrize("field", ["max_bytes", "max_archive_entries", "max_image_pixels"])
def test_policy_refuses_limits_that_would_switch_a_check_off(field: str) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        replace(POLICY, **{field: 0})


def test_no_refusal_carries_a_filename_or_content() -> None:
    with pytest.raises(IngestionError) as info:
        admit(b"consumer 9876543210 owes", "aadhaar-1234.pdf", POLICY)
    assert "9876543210" not in str(info.value)
    assert "aadhaar" not in str(info.value)


@pytest.mark.parametrize(
    ("payload", "filename"),
    [
        (b"consumer 9876543210 owes", "aadhaar-1234.pdf"),
        (PDF, "../aadhaar-1234.pdf"),
        (DOCX[: len(DOCX) // 2], "a.docx"),
        (_with_parts(DOCX, {"word/aadhaar-1234.bin\x00": b"x"}), "a.docx"),
        (_with_parts(DOCX, {"word/_rels/a.rels": b"<!DOCTYPE aadhaar-1234>"}), "a.docx"),
        (_pdf_with(body_extra=_stream_object(_OBJSTM, b"aadhaar-1234")), "a.pdf"),
        (b"\x89PNG\r\n\x1a\n" + b"aadhaar-1234" * 4, "a.png"),
    ],
)
def test_no_refusal_is_chained_to_an_error_that_could_carry_content(
    payload: bytes, filename: str
) -> None:
    with pytest.raises(IngestionError) as info:
        admit(payload, filename, POLICY)
    assert info.value.__cause__ is None
    assert info.value.__context__ is None
    assert "aadhaar" not in repr(info.value)
