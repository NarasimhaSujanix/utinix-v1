"""Per-page facts for a PDF, measured with PDFium: text-layer size, image coverage, vector-path
segments and non-Unicode Indic fonts.

`check_text_layer` (quality.py) uses these to tell a scanned page from a text page. Payloads are
untrusted: every PDFium handle is closed deterministically, and no failure carries document text
or the payload (invariant I-1).
"""

# pypdfium2 ships no usable type information, so pyright strict cannot see through its API.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
from __future__ import annotations

import ctypes
import re
from typing import Final

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import PageFacts

_IMAGE_OBJECTS: Final = [pdfium_raw.FPDF_PAGEOBJ_IMAGE]
_PATH_AND_TEXT_OBJECTS: Final = [pdfium_raw.FPDF_PAGEOBJ_PATH, pdfium_raw.FPDF_PAGEOBJ_TEXT]

# Non-Unicode Devanagari and Telugu fonts: their text layer is Latin gibberish ("fo|qr forj.k"),
# so the page must be read by OCR. Matched on the base font name with the subset prefix
# ("ABCDEF+") removed. Distinctive family names match anywhere in the name...
_LEGACY_FONT: Final = re.compile(
    r"kruti|devlys|chanakya|walkman|shree[-_ ]?(?:dev|lipi|ved|hin|tel)|aakriti|akruti|"
    r"sushila|shusha|akshar|shivaji|isfoc|eenadu|amar[-_ ]?ujala|marathi[-_ ]?(?:saral|kanak)|"
    r"aps[-_ ]?(?:c[-_ ]?)?dv|dv[-_ ]?tt",
    re.IGNORECASE,
)
# ...short ones only as the whole first word ("AgraBold", "Anu"; never "Agrandir", "Anuphan").
_LEGACY_FONT_WORD: Final = re.compile(
    r"^(?:[Aa]gra|AGRA|[Aa]man|AMAN|[Kk]rishna|KRISHNA|APS|[Aa]nu(?:[Tt]elugu|[Tt]el)?|ANU)"
    r"(?![a-z])"
)
_SUBSET_PREFIX: Final = re.compile(r"^[A-Z]{6}\+")
_MAX_FONT_CHECKS: Final = 400  # text objects inspected per page


def is_legacy_font(name: str) -> bool:
    """A PDF base font name of a non-Unicode Indic font (Kruti Dev, DevLys, Chanakya, ...)."""
    base = _SUBSET_PREFIX.sub("", name.strip())
    return bool(_LEGACY_FONT.search(base) or _LEGACY_FONT_WORD.match(base))


def _open(payload: bytes) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(payload)
    except pdfium.PdfiumError as exc:
        if exc.err_code == pdfium_raw.FPDF_ERR_PASSWORD:
            raise IngestionError(FailureReason.ENCRYPTED, "pdf_encrypted") from None
        raise IngestionError(FailureReason.CORRUPT, "pdf_open_failed") from None


def _text_chars(page: pdfium.PdfPage) -> int:
    textpage = page.get_textpage()
    try:
        return sum(1 for char in textpage.get_text_range() if not char.isspace())
    finally:
        textpage.close()


def _page_bounds(obj: pdfium.PdfObject) -> tuple[float, float, float, float]:
    """`obj`'s bounds in page space.

    PDFium reports an object nested in a Form XObject in that form's space: the form's own
    /Matrix is applied, the `cm` that placed the form is not. Each enclosing form object's
    matrix holds exactly that placement, so they are applied innermost first.
    """
    bounds = obj.get_bounds()
    container = obj.container
    while container is not None:
        bounds = container.get_matrix().on_rect(*bounds)
        container = container.container
    return bounds


def _image_coverage(page: pdfium.PdfPage) -> float:
    left, bottom, right, top = page.get_bbox()
    area = (right - left) * (top - bottom)
    if area <= 0:
        return 0.0
    covered = 0.0
    # Only image objects are yielded, at any form depth; a form object itself never counts.
    for obj in page.get_objects(filter=_IMAGE_OBJECTS):
        try:
            x0, y0, x1, y1 = _page_bounds(obj)
        finally:
            obj.close()
        width = min(x1, right) - max(x0, left)
        height = min(y1, top) - max(y0, bottom)
        if width > 0 and height > 0:
            covered += width * height
    return min(covered / area, 1.0)


def _font_name(obj: pdfium.PdfObject) -> str:
    font = pdfium_raw.FPDFTextObj_GetFont(obj.raw)
    if not font:
        return ""
    size = pdfium_raw.FPDFFont_GetBaseFontName(font, None, 0)
    if size <= 1:
        return ""
    buffer = ctypes.create_string_buffer(size)
    pdfium_raw.FPDFFont_GetBaseFontName(font, buffer, size)
    return buffer.value.decode("latin-1")


def _path_segments_and_legacy_font(page: pdfium.PdfPage) -> tuple[int, bool]:
    """Segments over all vector paths, and whether any text object uses a legacy Indic font."""
    segments = fonts_checked = 0
    legacy = False
    for obj in page.get_objects(filter=_PATH_AND_TEXT_OBJECTS):
        try:
            if pdfium_raw.FPDFPageObj_GetType(obj.raw) == pdfium_raw.FPDF_PAGEOBJ_PATH:
                segments += max(pdfium_raw.FPDFPath_CountSegments(obj.raw), 0)
            elif not legacy and fonts_checked < _MAX_FONT_CHECKS:
                fonts_checked += 1
                legacy = is_legacy_font(_font_name(obj))
        finally:
            obj.close()
    return segments, legacy


def pdf_page_facts(payload: bytes) -> tuple[PageFacts, ...]:
    """Facts for every page, 1-based. Raises `IngestionError` when the PDF cannot be read."""
    document = _open(payload)
    try:
        facts: list[PageFacts] = []
        for index in range(len(document)):
            page = document[index]
            try:
                segments, legacy = _path_segments_and_legacy_font(page)
                facts.append(
                    PageFacts(index + 1, _text_chars(page), _image_coverage(page), segments, legacy)
                )
            finally:
                page.close()
        return tuple(facts)
    except pdfium.PdfiumError:
        # A page, text page or object PDFium cannot load: the file is damaged past its header.
        # `from None` keeps PDFium's message out of the failure (I-1).
        raise IngestionError(FailureReason.CORRUPT, "pdf_open_failed") from None
    finally:
        document.close()


def count_pdf_pages(payload: bytes) -> int:
    """Number of pages, without reading their content."""
    document = _open(payload)
    try:
        return len(document)
    finally:
        document.close()
