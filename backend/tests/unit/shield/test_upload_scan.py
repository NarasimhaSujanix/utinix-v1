"""``scan_upload`` is the last gate before Lens: EICAR, format-aware rules and an
optional plug-in scanner, keyed off the MIME sniffer's verified type."""

from __future__ import annotations

import io
import zipfile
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
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("[Content_Types].xml", b"<?xml version='1.0'?><Types/>")
        archive.writestr("word/document.xml", b"<?xml version='1.0'?><document/>")
        for name, body in (extra or {}).items():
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
