"""``scan_upload`` is the last gate before Lens: EICAR, format-aware rules and an
optional plug-in scanner, keyed off the MIME sniffer's verified type."""

from __future__ import annotations

import io
import zipfile
import zlib
from dataclasses import dataclass, field

import pytest

from utinix.shield.api import scan_upload
from utinix.shield.ports import Outcome, UploadVerdict
from utinix.vault.ports import ATTACHMENT_MIME, MAX_ATTACHMENT_BYTES

PDF = ATTACHMENT_MIME["pdf"]
DOCX = ATTACHMENT_MIME["docx"]
TXT = ATTACHMENT_MIME["txt"]
JSON = ATTACHMENT_MIME["json"]

# The EICAR anti-malware test signature. Assembled with ``+`` so the full string never
# sits as one literal in source, keeping file-level AV tools quiet.
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def _tiny_pdf(body: bytes = b"1 0 obj\n<< /Type /Catalog >>\nendobj\n") -> bytes:
    return b"%PDF-1.4\n" + body + b"%%EOF\n"


def _tiny_docx(extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    parts = {
        "[Content_Types].xml": b"<?xml version='1.0'?><Types/>",
        "word/document.xml": b"<?xml version='1.0'?><document/>",
        **(extra or {}),  # a test may replace a default part
    }
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in parts.items():
            archive.writestr(name, body)
    return buf.getvalue()


@dataclass
class _FakeScanner:
    """Satisfies ``MalwareScanner`` structurally (it is a ``Protocol``)."""

    verdict: UploadVerdict
    calls: list[tuple[int, str]] = field(default_factory=list[tuple[int, str]])

    async def scan(self, payload: bytes, mime: str) -> UploadVerdict:
        self.calls.append((len(payload), mime))
        return self.verdict


async def test_a_clean_pdf_passes() -> None:
    verdict = await scan_upload(_tiny_pdf(), PDF)
    assert verdict.outcome is Outcome.PASS
    assert not verdict.blocked()


async def test_a_clean_docx_passes() -> None:
    verdict = await scan_upload(_tiny_docx(), DOCX)
    assert verdict.outcome is Outcome.PASS


async def test_a_clean_txt_passes() -> None:
    verdict = await scan_upload(b"just text", TXT)
    assert verdict.outcome is Outcome.PASS


async def test_a_clean_json_passes() -> None:
    verdict = await scan_upload(b'{"a": 1}', JSON)
    assert verdict.outcome is Outcome.PASS


async def test_an_eicar_payload_is_refused_regardless_of_mime() -> None:
    verdict = await scan_upload(b"prefix " + EICAR + b" suffix", TXT)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "malware_eicar"


async def test_a_mime_outside_the_whitelist_is_refused() -> None:
    verdict = await scan_upload(b"data", "application/x-msdownload")
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "unsupported_mime"


async def test_an_oversize_payload_is_refused_before_anything_else() -> None:
    payload = b"\0" * (MAX_ATTACHMENT_BYTES + 1)
    verdict = await scan_upload(payload, TXT)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "upload_too_large"


async def test_an_encrypted_pdf_is_refused() -> None:
    body = b"1 0 obj\n<< /Encrypt 2 0 R /Root 3 0 R >>\nendobj\n"
    verdict = await scan_upload(_tiny_pdf(body), PDF)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "pdf_encrypted"


async def test_a_pdf_with_javascript_is_refused() -> None:
    body = b"1 0 obj\n<< /S /JavaScript /JS (alert('x')) >>\nendobj\n"
    verdict = await scan_upload(_tiny_pdf(body), PDF)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "pdf_javascript"


async def test_a_pdf_with_an_embedded_file_is_refused() -> None:
    body = b"1 0 obj\n<< /Type /EmbeddedFile >>\nendobj\n"
    verdict = await scan_upload(_tiny_pdf(body), PDF)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "pdf_embedded_file"


async def test_a_pdf_name_token_does_not_false_match_a_longer_name() -> None:
    body = b"1 0 obj\n<< /JavaScriptEscaped (ok) >>\nendobj\n"
    verdict = await scan_upload(_tiny_pdf(body), PDF)
    assert verdict.outcome is Outcome.PASS


async def test_a_docx_with_a_macro_project_is_refused() -> None:
    bytes_ = _tiny_docx({"word/vbaProject.bin": b"MACRO"})
    verdict = await scan_upload(bytes_, DOCX)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "macro_enabled"


async def test_a_docx_that_is_not_a_valid_zip_is_refused() -> None:
    verdict = await scan_upload(b"this is not a zip file", DOCX)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "docx_bad_zip"


def _encrypted_entry(docx: bytes) -> bytes:
    """Mark the first entry ([Content_Types].xml) encrypted in its local and central headers,
    so ``ZipFile.open`` raises ``RuntimeError`` ("password required")."""
    data = bytearray(docx)
    local, central = data.find(b"PK\x03\x04"), data.find(b"PK\x01\x02")
    data[local + 6] |= 0x01  # general purpose flag, bit 0: encrypted
    data[central + 8] |= 0x01
    return bytes(data)


async def test_a_docx_with_an_encrypted_entry_is_refused_not_raised() -> None:
    """#644 review: an encrypted entry raised ``RuntimeError`` out of the scan, so the chat
    file worker never released or counted the file and it stayed claimed forever."""
    verdict = await scan_upload(_encrypted_entry(_tiny_docx()), DOCX)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "docx_bad_zip"


async def test_a_plug_in_scanner_is_called_after_the_format_rules() -> None:
    scanner = _FakeScanner(UploadVerdict(Outcome.PASS))
    verdict = await scan_upload(b"hello", TXT, scanner=scanner)
    assert verdict.outcome is Outcome.PASS
    assert scanner.calls == [(5, TXT)]


async def test_a_plug_in_scanner_can_block_with_its_own_reason() -> None:
    scanner = _FakeScanner(
        UploadVerdict(Outcome.BLOCK, reason="malware_signature", rail="clamav"),
    )
    verdict = await scan_upload(b"payload", TXT, scanner=scanner)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "malware_signature"
    assert verdict.rail == "clamav"


async def test_a_plug_in_scanner_is_not_consulted_when_format_rules_already_blocked() -> None:
    scanner = _FakeScanner(UploadVerdict(Outcome.PASS))
    bytes_ = _tiny_docx({"word/vbaProject.bin": b"MACRO"})
    verdict = await scan_upload(bytes_, DOCX, scanner=scanner)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "macro_enabled"
    assert scanner.calls == []


@pytest.mark.parametrize("mime", [PDF, DOCX, TXT, JSON])
async def test_eicar_wins_over_format_specific_scans(mime: str) -> None:
    # EICAR is checked before format-aware rules so any transport is refused the same way.
    payload = EICAR + b"\n" + _tiny_pdf()
    verdict = await scan_upload(payload, mime)
    assert verdict.outcome is Outcome.BLOCK
    assert verdict.reason == "malware_eicar"


# ------------------------------------------------------------------ obfuscated forms (#459)


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        (b"/J#61vaScript", "pdf_javascript"),
        (b"/#4A#53", "pdf_javascript"),  # /JS
        (b"/Embedded#46ile", "pdf_embedded_file"),
        (b"/#45ncrypt", "pdf_encrypted"),
    ],
)
async def test_a_pdf_name_written_with_hex_escapes_is_still_refused(
    name: bytes, reason: str
) -> None:
    pdf = _tiny_pdf(b"1 0 obj\n<< /Type /Catalog " + name + b" (x) >>\nendobj\n")
    verdict = await scan_upload(pdf, PDF)
    assert verdict.blocked()
    assert verdict.reason == reason


def _object_stream_pdf(objects: bytes, *, filter_name: bytes = b"/FlateDecode") -> bytes:
    data = zlib.compress(objects) if filter_name == b"/FlateDecode" else objects
    return _tiny_pdf(
        b"5 0 obj\n<< /Type /ObjStm /N 1 /First 4 /Filter "
        + filter_name
        + b" /Length "
        + str(len(data)).encode()
        + b" >>\nstream\n"
        + data
        + b"\nendstream\nendobj\n"
    )


async def test_javascript_hidden_in_a_compressed_object_stream_is_refused() -> None:
    pdf = _object_stream_pdf(b"6 0 << /S /JavaScript /JS (app.alert(1)) >>")
    assert b"JavaScript" not in pdf  # invisible to a raw byte search
    verdict = await scan_upload(pdf, PDF)
    assert verdict.reason == "pdf_javascript"


async def test_an_object_stream_with_clean_objects_passes() -> None:
    verdict = await scan_upload(_object_stream_pdf(b"6 0 << /Type /Font /F1 1 >>"), PDF)
    assert verdict.outcome is Outcome.PASS


async def test_an_object_stream_that_cannot_be_decoded_is_refused() -> None:
    """Fail closed: objects we cannot read might hold anything."""
    pdf = _object_stream_pdf(b"<414243>", filter_name=b"/ASCIIHexDecode")
    verdict = await scan_upload(pdf, PDF)
    assert verdict.reason == "pdf_unscannable"


async def test_a_compression_bomb_object_stream_is_refused_not_expanded() -> None:
    pdf = _object_stream_pdf(b"\0" * (64 * 1024 * 1024))
    verdict = await scan_upload(pdf, PDF)
    assert verdict.reason == "pdf_unscannable"


async def test_a_renamed_macro_part_found_by_content_type_is_refused() -> None:
    docx = _tiny_docx(
        {
            "[Content_Types].xml": b"<Types><Override PartName='/word/x.bin' "
            b"ContentType='application/vnd.ms-office.vbaProject'/></Types>",
            "word/x.bin": b"\xd0\xcf\x11\xe0",
        }
    )
    verdict = await scan_upload(docx, DOCX)
    assert verdict.reason == "macro_enabled"


async def test_a_macro_relationship_is_refused() -> None:
    docx = _tiny_docx(
        {
            "word/_rels/document.xml.rels": b"<Relationships><Relationship Type="
            b"'http://schemas.microsoft.com/office/2006/relationships/vbaProject' "
            b"Target='other.bin'/></Relationships>"
        }
    )
    verdict = await scan_upload(docx, DOCX)
    assert verdict.reason == "macro_enabled"


async def test_a_macro_enabled_main_document_type_is_refused() -> None:
    docx = _tiny_docx(
        {
            "[Content_Types].xml": b"<Types><Override PartName='/word/document.xml' ContentType="
            b"'application/vnd.ms-word.document.macroEnabled.main+xml'/></Types>"
        }
    )
    verdict = await scan_upload(docx, DOCX)
    assert verdict.reason == "macro_enabled"


async def test_a_macro_part_name_in_another_case_is_refused() -> None:
    verdict = await scan_upload(_tiny_docx({"word/VBAPROJECT.BIN": b"x"}), DOCX)
    assert verdict.reason == "macro_enabled"
