"""PDFium text extractor: paragraphs per page, page facts, and typed failures.

Ported from the hybrid pipeline's PDF tests (text part; boxes arrive with the box work):
user and owner passwords, corrupt and truncated files, a zero-area media box, a rotated page.
"""

from __future__ import annotations

import time
from io import BytesIO

import pypdf
import pytest

from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.lens.internal.extractors import pdfium_text
from utinix.lens.internal.extractors.pdfium_text import PdfiumTextExtractor, group_lines
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta, ParsedDocument

_META = DocumentMeta(title="policy.pdf", media_type="application/pdf")
_ONE = "The distribution company bills a contracted load charge."
_TWO = "Meter reading happens every billing cycle."


def _parse(payload: bytes) -> ParsedDocument:
    return PdfiumTextExtractor().parse(payload, _META)


def _encrypt(pdf: bytes, *, user: str, owner: str) -> bytes:
    writer = pypdf.PdfWriter(clone_from=BytesIO(pdf))
    writer.encrypt(user_password=user, owner_password=owner, algorithm="RC4-128")
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def test_claims_pdf_only() -> None:
    assert PdfiumTextExtractor().media_types == frozenset({"application/pdf"})


def test_each_page_becomes_paragraphs_with_page_numbers_and_facts() -> None:
    doc = _parse(minimal_pdf([_ONE, _TWO]))
    assert doc.meta.page_count == 2
    assert [(b.kind, b.page) for b in doc.blocks] == [
        (BlockKind.PARAGRAPH, 1),
        (BlockKind.PARAGRAPH, 2),
    ]
    assert "contracted load" in doc.blocks[0].text
    assert "billing cycle" in doc.blocks[1].text
    assert [f.page for f in doc.pages] == [1, 2]
    assert all(f.text_chars > 0 for f in doc.pages)


def test_title_comes_from_the_caller_not_the_file() -> None:
    assert _parse(minimal_pdf([_ONE])).meta.title == "policy.pdf"


def test_a_page_without_text_has_facts_but_no_blocks() -> None:
    doc = _parse(minimal_pdf([_ONE, None]))
    assert {b.page for b in doc.blocks} == {1}
    assert doc.pages[1].image_coverage > 0.9
    assert doc.pages[1].text_chars == 0


def test_user_password_is_refused() -> None:
    locked = _encrypt(minimal_pdf([_ONE]), user="user", owner="owner")
    with pytest.raises(IngestionError) as info:
        _parse(locked)
    assert info.value.reason is FailureReason.ENCRYPTED
    assert info.value.detail_code == "pdf_encrypted"


def test_owner_password_only_opens() -> None:
    doc = _parse(_encrypt(minimal_pdf([_ONE]), user="", owner="owner"))
    assert "contracted load" in doc.text()


def test_corrupt_is_typed_without_leaking_content() -> None:
    garbage = b"%PDF-1.7\n" + bytes(range(256)) * 40
    with pytest.raises(IngestionError) as info:
        _parse(garbage)
    assert info.value.reason is FailureReason.CORRUPT
    assert info.value.detail_code == "pdf_open_failed"
    assert "PDF" not in str(info.value)


def test_not_a_pdf_at_all_is_corrupt() -> None:
    with pytest.raises(IngestionError) as info:
        _parse(b"")
    assert info.value.reason is FailureReason.CORRUPT


def test_truncated_is_typed_or_recovered() -> None:
    pdf = minimal_pdf([_ONE * 3 for _ in range(4)])
    with pytest.raises(IngestionError) as info:  # no xref or trailer: PDFium refuses it
        _parse(pdf[: len(pdf) * 2 // 3])
    assert info.value.reason is FailureReason.CORRUPT
    assert info.value.detail_code == "pdf_open_failed"


def test_zero_area_mediabox_still_reads_the_text() -> None:
    doc = _parse(minimal_pdf([_ONE], mediabox=(0, 0, 0, 0)))
    assert "contracted load" in doc.text()
    assert doc.pages[0].image_coverage == 0.0


@pytest.mark.parametrize("rotate", [90, 180, 270])
def test_rotated_page_reads_the_text(rotate: int) -> None:
    doc = _parse(minimal_pdf([_ONE], rotate=rotate))
    assert "distribution company" in doc.text()
    assert doc.blocks[0].page == 1


def test_wrapped_lines_join_into_one_paragraph_and_far_lines_split() -> None:
    near = [("first line", (0.0, 90.0, 80.0, 100.0)), ("second line", (0.0, 79.0, 80.0, 89.0))]
    far = [*near, ("new paragraph", (0.0, 20.0, 80.0, 30.0))]
    assert group_lines(near) == ["first line\nsecond line"]
    assert group_lines(far) == ["first line\nsecond line", "new paragraph"]
    same = [("left", (0.0, 90.0, 30.0, 100.0)), ("right", (40.0, 90.0, 80.0, 100.0))]
    assert group_lines(same) == ["left right"]


def _many_objects_pdf(count: int, *, per_object: str = "a") -> bytes:
    """One page with `count` separate tiny text objects."""
    body = " ".join(
        f"BT /F1 1 Tf {1 + i % 190} {1 + i // 190} Td ({per_object}) Tj ET" for i in range(count)
    )
    return minimal_pdf([body])


def test_many_tiny_text_objects_finish_fast() -> None:
    started = time.monotonic()
    doc = _parse(_many_objects_pdf(20_000))
    assert doc.blocks
    assert time.monotonic() - started < 5.0


def test_a_page_over_the_character_cap_is_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdfium_text, "_MAX_PAGE_CHARS", 20)
    with pytest.raises(IngestionError) as info:
        _parse(minimal_pdf([_ONE]))
    assert info.value.reason is FailureReason.TOO_LARGE
    assert info.value.detail_code == "pdf_page_text_too_large"


def test_a_document_over_the_page_cap_is_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdfium_text, "_MAX_PAGES", 2)
    with pytest.raises(IngestionError) as info:
        _parse(minimal_pdf([_ONE, _ONE, _ONE]))
    assert info.value.detail_code == "pdf_too_many_pages"
