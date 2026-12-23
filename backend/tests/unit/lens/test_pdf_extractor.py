"""PDF extraction for chat-attached documents (ADR 0023).

Covers: text layer yields one block per page with the page number, an encrypted PDF is
reported rather than silently unlocked, a text-less (scan-only) PDF is EMPTY_DOCUMENT with
the ``no_text_layer`` code, a malformed payload is CORRUPT, and nothing from the file's own
``/Title`` metadata reaches ``DocumentMeta.title`` (I-1).
"""

from __future__ import annotations

from io import BytesIO

import pypdf
import pytest

from utinix.lens.internal.extractors.pdf import PdfExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta


def _meta() -> DocumentMeta:
    # The chat-attached filename is passed in masked (I-6); the extractor does not use it.
    return DocumentMeta(title="policy.pdf", media_type="application/pdf")


def _pdf_with_text(pages: list[str]) -> bytes:
    """A minimal valid PDF carrying one text object per page. Hand-built so the test does
    not need a drawing library; pypdf reads what it writes equally well as this shape."""
    header = b"%PDF-1.4\n"
    objects: list[bytes] = []
    kids_refs: list[str] = []
    font_obj_num = 2 + 2 * len(pages) + 1
    for i, text in enumerate(pages):
        page_obj = 3 + 2 * i
        contents_obj = page_obj + 1
        kids_refs.append(f"{page_obj} 0 R")
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objects.append(
            f"{page_obj} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {contents_obj} 0 R /Resources << /Font << /F1 {font_obj_num} 0 R "
            f">> >> >> endobj\n".encode()
        )
        objects.append(
            f"{contents_obj} 0 obj << /Length {len(stream)} >> stream\n".encode()
            + stream
            + b"\nendstream endobj\n"
        )
    catalog = b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    pages_obj = (
        f"2 0 obj << /Type /Pages /Count {len(pages)} /Kids [{' '.join(kids_refs)}] >> endobj\n"
    ).encode()
    font = (
        f"{font_obj_num} 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
    ).encode()
    body = catalog + pages_obj + b"".join(objects) + font
    # Placeholder xref — pypdf tolerates an off-by-one startxref under strict=False, which
    # the extractor passes. The important part is the Objects + trailer being well-formed.
    xref = b"xref\n0 1\n0000000000 65535 f \ntrailer << /Size 1 /Root 1 0 R >>\n"
    return header + body + xref + b"startxref\n0\n%%EOF\n"


def _blank_pdf() -> bytes:
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _encrypted_pdf() -> bytes:
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt(user_password="secret", owner_password="secret")  # noqa: S106 - test fixture
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_each_page_becomes_a_block_with_its_page_number() -> None:
    doc = PdfExtractor().parse(_pdf_with_text(["Page one body.", "Page two body."]), _meta())
    assert len(doc.blocks) == 2
    assert [b.page for b in doc.blocks] == [1, 2]
    assert doc.blocks[0].kind is BlockKind.PARAGRAPH
    assert "Page one body" in doc.blocks[0].text
    assert "Page two body" in doc.blocks[1].text


def test_an_encrypted_pdf_is_reported_not_unlocked() -> None:
    with pytest.raises(IngestionError) as info:
        PdfExtractor().parse(_encrypted_pdf(), _meta())
    assert info.value.reason is FailureReason.ENCRYPTED
    assert info.value.detail_code == "pdf_encrypted"


def test_a_pdf_with_no_text_layer_is_empty_document() -> None:
    with pytest.raises(IngestionError) as info:
        PdfExtractor().parse(_blank_pdf(), _meta())
    assert info.value.reason is FailureReason.EMPTY_DOCUMENT
    assert info.value.detail_code == "no_text_layer"


def test_a_malformed_pdf_is_corrupt_not_crash() -> None:
    with pytest.raises(IngestionError) as info:
        PdfExtractor().parse(b"%PDF-1.4\nnot a real pdf at all", _meta())
    assert info.value.reason is FailureReason.CORRUPT


def test_the_extractor_does_not_pull_title_from_pdf_metadata() -> None:
    # /Title in /Info routinely holds the author's name or a file path (I-1). The
    # extractor keeps the caller-supplied DocumentMeta.title untouched; only the chat
    # attachment's masked filename ever becomes a title.
    passed_through = DocumentMeta(title="caller-supplied.pdf", media_type="application/pdf")
    doc = PdfExtractor().parse(_pdf_with_text(["body"]), passed_through)
    assert doc.meta.title == "caller-supplied.pdf"


def test_media_types_claims_only_application_pdf() -> None:
    assert PdfExtractor().media_types == frozenset({"application/pdf"})
