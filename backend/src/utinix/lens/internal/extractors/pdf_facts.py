"""Per-page facts for a PDF, measured with PDFium: text-layer size and image coverage.

`check_text_layer` (quality.py) uses these to tell a scanned page from a text page. Payloads are
untrusted: every PDFium handle is closed deterministically, and no failure carries document text
or the payload (invariant I-1).
"""

# pypdfium2 ships no usable type information, so pyright strict cannot see through its API.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
from __future__ import annotations

from typing import Final

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import PageFacts

_IMAGE_OBJECTS: Final = [pdfium_raw.FPDF_PAGEOBJ_IMAGE]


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


def pdf_page_facts(payload: bytes) -> tuple[PageFacts, ...]:
    """Facts for every page, 1-based. Raises `IngestionError` when the PDF cannot be read."""
    document = _open(payload)
    try:
        facts: list[PageFacts] = []
        for index in range(len(document)):
            page = document[index]
            try:
                facts.append(PageFacts(index + 1, _text_chars(page), _image_coverage(page)))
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
