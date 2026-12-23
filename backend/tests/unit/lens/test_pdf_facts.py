# pypdfium2 ships no usable type information (see pdf_facts.py).
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false
from __future__ import annotations

import pytest

pytest.importorskip("pypdfium2")

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.lens.internal.extractors import pdf_facts
from utinix.lens.internal.extractors.pdf_facts import (
    count_pdf_pages,
    is_legacy_font,
    pdf_page_facts,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import DocumentMeta, PageFacts, ParsedDocument
from utinix.lens.internal.quality import check_text_layer, legacy_text

pytestmark = pytest.mark.parsers

_TEXT = "The quarterly tariff order applies from the first of April"


def _document(pages: tuple[PageFacts, ...]) -> ParsedDocument:
    return ParsedDocument(meta=DocumentMeta(title="", media_type="application/pdf"), pages=pages)


def test_text_page_has_chars_and_no_images() -> None:
    (facts,) = pdf_page_facts(minimal_pdf([_TEXT]))
    assert facts.page == 1
    assert facts.text_chars == len(_TEXT.replace(" ", ""))
    assert facts.image_coverage == 0.0


def test_image_page_is_fully_covered() -> None:
    (facts,) = pdf_page_facts(minimal_pdf([None]))
    assert facts.text_chars == 0
    assert facts.image_coverage > 0.95


def test_pdf_with_one_scanned_page_among_text_pages_is_ingested() -> None:
    facts = pdf_page_facts(minimal_pdf([_TEXT, None, _TEXT]))
    assert [f.page for f in facts] == [1, 2, 3]
    check_text_layer(_document(facts))  # one picture page does not refuse the document


def test_mostly_scanned_pdf_needs_ocr() -> None:
    facts = pdf_page_facts(minimal_pdf([_TEXT, None, None]))
    with pytest.raises(IngestionError) as info:
        check_text_layer(_document(facts))
    assert info.value.reason is FailureReason.EXTRACTION_FAILED
    assert info.value.detail_code == "needs_ocr"


def test_all_scanned_pdf_is_no_text_layer() -> None:
    facts = pdf_page_facts(minimal_pdf([None, None]))
    with pytest.raises(IngestionError) as info:
        check_text_layer(_document(facts))
    assert info.value.reason is FailureReason.EMPTY_DOCUMENT
    assert info.value.detail_code == "no_text_layer"


def test_count_pdf_pages() -> None:
    assert count_pdf_pages(minimal_pdf([_TEXT, None, _TEXT, _TEXT])) == 4


def test_garbage_bytes_are_corrupt() -> None:
    for call in (pdf_page_facts, count_pdf_pages):
        with pytest.raises(IngestionError) as info:
            call(b"not a pdf at all")
        assert info.value.reason is FailureReason.CORRUPT
        assert info.value.detail_code == "pdf_open_failed"


def test_password_error_is_encrypted(monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(_payload: bytes) -> pdfium.PdfDocument:
        raise pdfium.PdfiumError("secret-text", err_code=pdfium_raw.FPDF_ERR_PASSWORD)

    monkeypatch.setattr(pdf_facts.pdfium, "PdfDocument", locked)
    for call in (pdf_page_facts, count_pdf_pages):
        with pytest.raises(IngestionError) as info:
            call(b"%PDF-1.4")
        assert info.value.reason is FailureReason.ENCRYPTED
        assert info.value.detail_code == "pdf_encrypted"
        assert "secret-text" not in str(info.value)


def _locked(pdf: bytes) -> bytes:
    """`pdf` with a Standard security handler whose user password is not empty."""
    encrypt = (
        b"/Encrypt << /Filter /Standard /V 1 /R 2 /Length 40 /P -4"
        b" /O <" + b"11" * 32 + b"> /U <" + b"22" * 32 + b"> >>"
        b" /ID [<" + b"33" * 16 + b"> <" + b"33" * 16 + b">]"
    )
    return pdf.replace(b"/Root 1 0 R >>", b"/Root 1 0 R " + encrypt + b" >>")


def test_real_encrypted_pdf_is_encrypted() -> None:
    for call in (pdf_page_facts, count_pdf_pages):
        with pytest.raises(IngestionError) as info:
            call(_locked(minimal_pdf([_TEXT])))
        assert info.value.reason is FailureReason.ENCRYPTED
        assert info.value.detail_code == "pdf_encrypted"


def test_page_error_after_open_is_corrupt_without_its_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(_page: pdfium.PdfPage) -> int:
        raise pdfium.PdfiumError("secret-text")

    monkeypatch.setattr(pdf_facts, "_text_chars", broken)
    with pytest.raises(IngestionError) as info:
        pdf_page_facts(minimal_pdf([_TEXT]))
    assert info.value.reason is FailureReason.CORRUPT
    assert info.value.detail_code == "pdf_open_failed"
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__
    assert "secret-text" not in str(info.value)


@pytest.mark.parametrize(
    ("form_cms", "expected"),
    [
        # Placed by a scaling `cm` on the page: PDFium reports the image in form space.
        (("200 0 0 200 0 0",), 1.0),
        # Translated and scaled onto the right half of the page.
        (("100 0 0 200 100 0",), 0.5),
        # The scale sits inside the outer form, not on the page.
        (("1 0 0 1 0 0", "200 0 0 200 0 0"), 1.0),
        # Three forms deep, scaled at two levels. The forms themselves never count.
        (("2 0 0 2 0 0", "50 0 0 100 0 0", "1 0 0 1 0 0"), 0.5),
    ],
)
def test_image_inside_form_xobjects_counts_in_page_space(
    form_cms: tuple[str, ...], expected: float
) -> None:
    (facts,) = pdf_page_facts(minimal_pdf([None], form_cms=form_cms))
    assert facts.text_chars == 0
    assert facts.image_coverage == pytest.approx(expected, abs=0.02)


def test_scanned_page_drawn_through_a_scaled_form_still_needs_ocr() -> None:
    facts = pdf_page_facts(minimal_pdf([_TEXT, None, None], form_cms=("200 0 0 200 0 0",)))
    with pytest.raises(IngestionError) as info:
        check_text_layer(_document(facts))
    assert info.value.detail_code == "needs_ocr"


LEGACY_NAMES = [
    "KrutiDev010", "ABCDEF+KrutiDev010", "Kruti Dev 010", "DevLys010", "Chanakya",
    "Walkman-Chanakya905", "Shree-Lipi", "ShreeLipiDev", "SHREE_DEV_0714", "Shree-Tel-0900",
    "AkrutiDevPriya", "APS-DV-Prakash", "APS-C-DV-Prakash", "Agra", "AgraBold",
    "XYZABC+Agra-Bold", "Krishna", "Krishna-Normal", "Shusha", "GHIJKL+Shusha02", "Aman",
    "AmanBold", "Anu", "AnuTelugu", "ABCDEF+Anu", "Akshar", "Shivaji01", "ISFOC-TTBorder",
    "Eenadu",
]  # fmt: skip
UNICODE_NAMES = [
    "Helvetica", "Arial", "ABCDEF+Calibri", "TimesNewRomanPSMT", "Mangal", "Nirmala UI",
    "NotoSansDevanagari-Regular", "Kokila", "Gautami", "Anuphan", "Amandine", "Krishnaraj",
    "Agrandir", "Apsara", "",
]  # fmt: skip


@pytest.mark.parametrize("name", LEGACY_NAMES)
def test_legacy_indic_font_names_are_recognised(name: str) -> None:
    assert is_legacy_font(name)


@pytest.mark.parametrize("name", UNICODE_NAMES)
def test_unicode_font_names_are_not_legacy(name: str) -> None:
    assert not is_legacy_font(name)


KRUTI = (
    "fo|qr fofu;ked vk;ksx ds vkns'k ds vuqlkj lHkh mi;ksDrkvksa dks fcy dk Hkqxrku le; "
    "ij djuk gksxk rFkk foyac ij C;kt ns; gksxkA ;g fu;e jkT; esa ykxw gS vkSj blds fy, "
    "vf/klwpuk tkjh dh xbZ gSA"
)
CHANAKYA = (
    "\u00e7\u00ce\u00f0\u00e0\u00e6 \u00d5U\u00e6\u00d8\u00f0 \u00b7\u00a4\u00e6 "
    "\u00d6\u00e9x\u00cc\u00e6\u00d9 \u00d7\u00e3U\u00e8\u00d9\u00f0 \u00b7\u00d4\u00a4 "
    "\u00a5\u00a2\u00cc \u00cc\u00b7\u00a4 \u00b7\u00a4\u00daU\u00d9\u00e6 "
    "\u00e3U\u00e6\u00f0\u00bb\u00e6 \u00cc\u00cd\u00e6 \u00e7\u00df\u00dc\u00a2\u00d5 "
    "\u00c2\u00daU \u00d8\u00e6\u00c1 \u00ce\u00f0\u00d8 "
    "\u00e3U\u00e6\u00f0\u00bb\u00e6\u00d0 "
) * 2
ENGLISH = (
    "The Commission directs the licensee to bill every consumer monthly; the late payment "
    "surcharge is 1.25 percent per month (see clause 4.2). Consumers with arrears of "
    "Rs. 10,000 or more shall be served notice under Section 56 of the Act."
)
FRENCH = (
    "Le pr\u00e9sent r\u00e8glement s'applique \u00e0 tous les consommateurs "
    "d'\u00e9lectricit\u00e9 \u00e0 compter de la date de publication; les tarifs "
    "r\u00e9vis\u00e9s entrent en vigueur d\u00e8s le premier jour du mois suivant."
)
HINDI = (
    "\u0935\u093f\u0926\u094d\u092f\u0941\u0924 \u0928\u093f\u092f\u093e\u092e\u0915 "
    "\u0906\u092f\u094b\u0917 \u0915\u0947 \u0906\u0926\u0947\u0936 \u0915\u0947 "
    "\u0905\u0928\u0941\u0938\u093e\u0930 \u0938\u092d\u0940 \u0909\u092a\u092d\u094b"
    "\u0915\u094d\u0924\u093e\u0913\u0902 \u0915\u094b \u092c\u093f\u0932 \u0915\u093e "
    "\u092d\u0941\u0917\u0924\u093e\u0928 \u0938\u092e\u092f \u092a\u0930 \u0915\u0930"
    "\u0928\u093e \u0939\u094b\u0917\u093e "
) * 2


@pytest.mark.parametrize(
    ("text", "legacy"),
    [
        (KRUTI, True),
        (CHANAKYA, True),
        (ENGLISH * 2, False),
        (FRENCH * 2, False),
        (HINDI, False),
        ("ds dk gS", False),
        (ENGLISH + " " + KRUTI[:40], False),
    ],
)
def test_legacy_text_is_recognised_by_its_content(text: str, legacy: bool) -> None:
    assert legacy_text(text) is legacy


def test_page_facts_count_paths_and_legacy_fonts() -> None:
    facts = pdf_page_facts(minimal_pdf([150, _TEXT]))
    assert facts[0].path_segments >= 150
    assert facts[1].path_segments == 0
    legacy = pdf_page_facts(minimal_pdf(["fo|qr forj.k dEiuh"], font="KrutiDev010"))
    assert legacy[0].legacy_font
    assert not facts[1].legacy_font


@pytest.mark.parametrize("font", ["ABCDEF+KrutiDev010", "Shusha02", "AnuTelugu", "Agra"])
def test_named_legacy_fonts_are_flagged_by_pdfium_and_pypdf(font: str) -> None:
    # The PDFium half: the pypdf extractor does not exist in this stack yet.
    (facts,) = pdf_page_facts(minimal_pdf(["fo|qr forj.k dEiuh"], font=font))
    assert facts.legacy_font
    (plain,) = pdf_page_facts(minimal_pdf([_TEXT]))
    assert not plain.legacy_font
