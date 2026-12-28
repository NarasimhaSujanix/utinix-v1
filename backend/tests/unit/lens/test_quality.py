"""The page quality check: scanned and garbled pages are refused, blank pages are not."""

from __future__ import annotations

from dataclasses import replace

import pytest

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, PageFacts, ParsedDocument
from utinix.lens.internal.quality import (
    broken_hindi,
    check_text_layer,
    ocr_reasons,
    pages_needing_ocr,
)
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


def _ocr_count() -> float:
    return METRICS.registry.get_sample_value("utinix_lens_pages_needing_ocr_total") or 0.0


def _share_doc(scans: int, total: int = 10) -> ParsedDocument:
    pages = tuple(
        PageFacts(n, 0, 0.9) if n <= scans else PageFacts(n, len(BODY), 0.0)
        for n in range(1, total + 1)
    )
    blocks = tuple(Block(BlockKind.PARAGRAPH, BODY, page=n) for n in range(scans + 1, total + 1))
    return _doc(*pages, blocks=blocks)


def test_one_image_cover_among_ten_pages_is_ingested_and_counted() -> None:
    before = _ocr_count()
    check_text_layer(_share_doc(1))
    assert _ocr_count() == before + 1


def test_more_than_half_the_pages_needing_ocr_is_needs_ocr() -> None:
    error = _refused(_share_doc(6))
    assert (error.reason, error.detail_code) == (FailureReason.EXTRACTION_FAILED, "needs_ocr")


def test_exactly_half_the_pages_needing_ocr_is_ingested() -> None:
    check_text_layer(_share_doc(5))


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


def test_a_stamped_cover_page_is_flagged_but_does_not_quarantine_the_document() -> None:
    stamped = PageFacts(1, len(SIGNATURE), 0.75)
    pages = (stamped, *(PageFacts(n, len(BODY), 0.0) for n in range(2, 11)))
    blocks = (
        Block(BlockKind.PARAGRAPH, SIGNATURE, page=1),
        *(Block(BlockKind.PARAGRAPH, BODY, page=n) for n in range(2, 11)),
    )
    document = _doc(*pages, blocks=blocks)
    assert ocr_reasons(document) == {1: "stamped_scan"}
    before = _ocr_count()
    check_text_layer(document)
    assert _ocr_count() == before + 1


def test_a_mostly_stamped_document_is_refused() -> None:
    stamped = PageFacts(2, len(SIGNATURE), 0.75)
    block = Block(BlockKind.PARAGRAPH, SIGNATURE, page=2)
    document = _doc(TEXT, stamped, PageFacts(3, len(SIGNATURE), 0.75), blocks=(block,))
    error = _refused(document)
    assert (error.reason, error.detail_code) == (FailureReason.EXTRACTION_FAILED, "needs_ocr")


def test_image_pages_do_not_inflate_the_token_floor() -> None:
    # One readable page of real text and nine image pages: refused for needing OCR (most pages),
    # never as too thin, because the floor counts readable pages only.
    pages = (PageFacts(1, len(BODY), 0.0), *(PageFacts(n, 0, 0.9) for n in range(2, 11)))
    error = _refused(_doc(*pages, blocks=(Block(BlockKind.PARAGRAPH, BODY, page=1),)))
    assert error.detail_code == "needs_ocr"
    # Five readable pages of exactly the floor and five image pages are ingested: the floor is
    # five tokens times five readable pages, not times ten.
    five = "one two three four five"
    pages = (
        *(PageFacts(n, 0, 0.9) for n in range(1, 6)),
        *(PageFacts(n, 40, 0.0) for n in range(6, 11)),
    )
    blocks = tuple(Block(BlockKind.PARAGRAPH, five, page=n) for n in range(6, 11))
    check_text_layer(_doc(*pages, blocks=blocks))


HINDI = (
    "अवकाश का आवेदन और स्वीकृति HRMS में होती है। नियमित कर्मचारी को वर्ष में 30 दिन का अर्जित "
    "अवकाश मिलता है। संविदा कर्मचारी को 12 दिन का आकस्मिक अवकाश मिलता है, न कि अर्जित अवकाश।"
)
# The same sentences as PDFium returns them from a PDF printed by a browser.
BROKEN_HINDI = (
    "अवका श का आवेदन और स्वी कृति HRMS में हो ती है। नि यमि त कर्मचा री को वर्ष में 30 दि न का "
    "अर्जि त अवका श मि लता है। संवि दा कर्मचा री को 12 दि न का आकस्मि क अवका श मि लता है, न कि "
    "अर्जि त अवका श।"
)


@pytest.mark.parametrize(
    ("text", "broken"),
    [
        (HINDI, False),
        (BROKEN_HINDI, True),
        (BROKEN_HINDI.replace(" ", "\n"), True),
        (f"{HINDI} (क) नियमित (ख) संविदा (ग) प्रशिक्षु (घ) अन्य", False),  # list labels
        (f"{HINDI} पशु व पक्षी, जल व वायु, दिन व रात, न आज न कल", False),  # one-letter words
        # Sound text with letters that stand alone: groups, annexures, table cells, "six", "and".
        ("समूह क, समूह ख, समूह ग और समूह घ के कर्मचारियों को 30 दिन का अर्जित अवकाश मिलता है। " * 3, False),
        ("परिशिष्ट क आवेदन पत्र परिशिष्ट ख अवकाश तालिका परिशिष्ट ज अपील परिशिष्ट झ निर्देश " * 3, False),
        ("चपरासी घ 1 लाइनमैन ग 3 श्रेणी क दर 3.10 श्रेणी ख दर 5.90 " * 5, False),
        ("प्रशिक्षु को छ माह का प्रशिक्षण और छ माह की परिवीक्षा मिलेगी। " * 3, False),
        ("कर्मचारी र अधिकारी दुवैले बिदा लिन सक्छन्। निर्णय समितिले गर्ने छ। " * 3, False),
        ("अनुसूची ज अवकाश अनुसूची झ वेतन अनुसूची ञ भत्ता अनुसूची ट पेंशन " * 4, False),
        ("सुनीता देवी म 34 लाइनमैन अनीता म 38 लिपिक सीता म 41 सहायक गीता म 29 अभियंता " * 2, False),
        ("Leave Rules. " + "अवका श नि यमि त दि न", False),  # too little to judge
        ("The licensee shall publish the tariff every year. " * 5, False),
    ],
)
def test_hindi_with_spaces_inside_its_words_needs_ocr(text: str, broken: bool) -> None:
    assert broken_hindi(text) is broken
    document = _doc(PageFacts(1, len(text), 0.0))
    document = replace(document, blocks=(Block(BlockKind.PARAGRAPH, text, 1),))
    assert ocr_reasons(document) == ({1: "broken_hindi"} if broken else {})


def test_broken_hindi_that_nothing_read_is_not_refused() -> None:
    """The mark is a guess, so it may choose the reader but not turn a document away."""
    document = replace(
        _doc(PageFacts(1, len(BROKEN_HINDI), 0.0)),
        blocks=(Block(BlockKind.PARAGRAPH, BROKEN_HINDI, 1),),
    )
    assert ocr_reasons(document) == {1: "broken_hindi"}
    check_text_layer(document)
