"""The page quality check: scanned and garbled pages are refused, blank pages are not."""

from __future__ import annotations

import pytest

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, PageFacts, ParsedDocument
from utinix.lens.internal.quality import check_text_layer, ocr_reasons, pages_needing_ocr
from utinix.pulse import METRICS

TEXT = PageFacts(1, 500, 0.0)
SCAN = PageFacts(2, 0, 0.9)
BLANK = PageFacts(3, 0, 0.0)


def _doc(*pages: PageFacts, blocks: tuple[Block, ...] = ()) -> ParsedDocument:
    return ParsedDocument(
        meta=DocumentMeta(title="", media_type="application/pdf"), blocks=blocks, pages=pages
    )


def test_text_page_passes() -> None:
    assert pages_needing_ocr(_doc(PageFacts(1, 500, 0.0))) == ()


def test_image_page_without_text_needs_ocr() -> None:
    assert pages_needing_ocr(_doc(PageFacts(1, 0, 0.9))) == (1,)


def test_blank_page_does_not_need_ocr() -> None:
    assert pages_needing_ocr(_doc(PageFacts(1, 0, 0.0))) == ()


def test_cover_with_title_text_and_a_full_text_layer_passes() -> None:
    assert pages_needing_ocr(_doc(PageFacts(1, 40, 0.3))) == ()
    assert pages_needing_ocr(_doc(PageFacts(1, 400, 1.0))) == ()
    # Spec-mandated: 40 chars of title over a full-page picture reads as a stamped scan.
    assert ocr_reasons(_doc(PageFacts(1, 40, 1.0))) == {1: "stamped_scan"}


def test_garbled_page_needs_ocr() -> None:
    text = "\ufffd" * 31 + "a" * 69
    block = Block(BlockKind.PARAGRAPH, text, page=1)
    assert pages_needing_ocr(_doc(PageFacts(1, 100, 0.0), blocks=(block,))) == (1,)


def test_mostly_clean_page_is_not_garbled() -> None:
    text = "\ufffd" * 30 + "a" * 70
    block = Block(BlockKind.PARAGRAPH, text, page=1)
    assert pages_needing_ocr(_doc(PageFacts(1, 100, 0.0), blocks=(block,))) == ()


def test_all_pages_scanned_is_no_text_layer() -> None:
    with pytest.raises(IngestionError) as info:
        check_text_layer(_doc(PageFacts(1, 0, 0.9), PageFacts(2, 0, 0.9)))
    assert info.value.reason is FailureReason.EMPTY_DOCUMENT
    assert info.value.detail_code == "no_text_layer"


def test_scanned_pages_plus_blank_pages_is_no_text_layer() -> None:
    with pytest.raises(IngestionError) as info:
        check_text_layer(_doc(PageFacts(1, 0, 0.9), PageFacts(2, 0, 0.0), PageFacts(3, 0, 0.9)))
    assert info.value.reason is FailureReason.EMPTY_DOCUMENT
    assert info.value.detail_code == "no_text_layer"


def test_some_pages_scanned_is_needs_ocr() -> None:
    with pytest.raises(IngestionError) as info:
        check_text_layer(_doc(TEXT, SCAN))
    assert info.value.reason is FailureReason.EXTRACTION_FAILED
    assert info.value.detail_code == "needs_ocr"


def test_text_and_blank_pages_pass() -> None:
    check_text_layer(_doc(TEXT, PageFacts(2, 0, 0.0)))


def test_document_without_pages_is_not_checked() -> None:
    check_text_layer(_doc())


def test_page_facts_reject_bad_values() -> None:
    for args in ((0, 1, 0.0), (1, -1, 0.0), (1, 1, 1.5), (1, 1, -0.1)):
        with pytest.raises(ValueError, match="invalid page facts"):
            PageFacts(*args)


def test_needs_ocr_counts_pages() -> None:
    before = METRICS.registry.get_sample_value("utinix_lens_pages_needing_ocr_total") or 0.0
    with pytest.raises(IngestionError):
        check_text_layer(_doc(TEXT, PageFacts(2, 0, 0.9), PageFacts(3, 0, 0.9)))
    check_text_layer(_doc(TEXT))  # a clean document counts nothing
    after = METRICS.registry.get_sample_value("utinix_lens_pages_needing_ocr_total")
    assert after == before + 2


SIGNATURE = "Digitally signed by Officer Name Date: 2024.06.01"
BODY = "Domestic consumers are billed in slabs and the tariff is revised each year. " * 8
LEGACY = "fu;e dk ds gS vkSj rFkk ls dks ij fd ;g bl x;k tks Hkh ugha gks " * 3


def _refused(document: ParsedDocument) -> IngestionError:
    with pytest.raises(IngestionError) as info:
        check_text_layer(document)
    return info.value


def test_scan_with_a_signature_text_layer_is_ocrd_whole() -> None:
    stamped = PageFacts(2, len(SIGNATURE), 0.75)
    block = Block(BlockKind.PARAGRAPH, SIGNATURE, page=2)
    document = _doc(TEXT, stamped, blocks=(block,))
    assert ocr_reasons(document) == {2: "stamped_scan"}
    # OCR is gated: the flagged page is refused, never indexed as only its stamp.
    error = _refused(document)
    assert (error.reason, error.detail_code) == (FailureReason.EXTRACTION_FAILED, "needs_ocr")


def test_text_drawn_as_outlines_is_ocrd() -> None:
    assert ocr_reasons(_doc(PageFacts(1, 0, 0.0, path_segments=2000))) == {1: "outlines"}
    footer = PageFacts(1, 20, 0.0, path_segments=2000)  # a page number does not hide the body
    assert ocr_reasons(_doc(footer)) == {1: "outlines"}
    error = _refused(_doc(PageFacts(1, 0, 0.0, path_segments=2000)))
    assert (error.reason, error.detail_code) == (FailureReason.EMPTY_DOCUMENT, "no_text_layer")
    assert pages_needing_ocr(_doc(PageFacts(1, 0, 0.0, path_segments=25))) == ()  # a few rules


def test_scan_with_a_full_ocr_layer_keeps_it() -> None:
    page = PageFacts(1, 800, 0.6)
    check_text_layer(_doc(page, blocks=(Block(BlockKind.PARAGRAPH, BODY, page=1),)))
    assert pages_needing_ocr(_doc(page)) == ()


def test_a_full_page_scan_with_its_own_text_layer_keeps_it() -> None:
    page = PageFacts(1, 300, 1.0)
    check_text_layer(_doc(page, blocks=(Block(BlockKind.PARAGRAPH, BODY, page=1),)))
    assert ocr_reasons(_doc(PageFacts(1, 299, 1.0))) == {1: "stamped_scan"}


def test_pdf_too_few_tokens_per_page() -> None:
    pages = tuple(PageFacts(n, 5 if n == 1 else 0, 0.0) for n in range(1, 11))
    block = Block(BlockKind.PARAGRAPH, "Annex", page=1)
    error = _refused(_doc(*pages, blocks=(block,)))
    assert (error.reason, error.detail_code) == (
        FailureReason.EXTRACTION_FAILED,
        "too_few_tokens_per_page",
    )
    five = Block(BlockKind.PARAGRAPH, "one two three four five", page=1)
    check_text_layer(_doc(PageFacts(1, 23, 0.0), blocks=(five,)))  # five tokens a page is enough


def test_a_renamed_legacy_font_page_goes_to_ocr_or_is_refused() -> None:
    body = Block(BlockKind.PARAGRAPH, BODY, page=1)
    gibberish = Block(BlockKind.PARAGRAPH, LEGACY, page=2)
    document = _doc(
        PageFacts(1, len(BODY), 0.0), PageFacts(2, len(LEGACY), 0.0), blocks=(body, gibberish)
    )
    assert ocr_reasons(document) == {2: "legacy_font"}  # found by content, not the font name
    error = _refused(document)
    assert (error.reason, error.detail_code) == (
        FailureReason.EXTRACTION_FAILED,
        "legacy_font_needs_ocr",
    )
    named = _doc(PageFacts(1, len(BODY), 0.0, legacy_font=True), blocks=(body,))
    assert ocr_reasons(named) == {1: "legacy_font"}
    english = _doc(PageFacts(1, len(BODY), 0.0), blocks=(body,))
    check_text_layer(english)  # ordinary English is not mistaken for a legacy layer
