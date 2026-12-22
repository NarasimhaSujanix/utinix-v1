"""Builds minimal PDFs in memory for tests, so no binary fixture is committed."""

from __future__ import annotations

from collections.abc import Sequence

_PAGE_SIZE = 200
_IMAGE_STREAM = b"\x80"


def _text_content(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 12 Tf 20 100 Td ({escaped}) Tj ET".encode("latin-1")


def minimal_pdf(pages: Sequence[str | None], *, image_in_form: bool = False) -> bytes:
    """A `str` page draws that text in Helvetica; `None` draws a full-page grey image.

    With `image_in_form`, the image is drawn from inside a Form XObject instead of the page.
    """
    count = len(pages)
    form_id = 5 + 2 * count
    image_draw = f"q {_PAGE_SIZE} 0 0 {_PAGE_SIZE} 0 0 cm /Im1 Do Q".encode("latin-1")
    # Objects: 1 catalog, 2 page tree, 3 font, 4 image, a page and a content per page, a form.
    bodies: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        4: (
            b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray"
            b" /BitsPerComponent 8 /Length %d >>\nstream\n%s\nendstream"
            % (len(_IMAGE_STREAM), _IMAGE_STREAM)
        ),
    }
    kids: list[str] = []
    for index, page in enumerate(pages):
        page_id, content_id = 5 + 2 * index, 6 + 2 * index
        kids.append(f"{page_id} 0 R")
        if page is None:
            stream = b"/Fm1 Do" if image_in_form else image_draw
        else:
            stream = _text_content(page)
        bodies[content_id] = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)
        bodies[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_PAGE_SIZE} {_PAGE_SIZE}]"
            f" /Resources << /Font << /F1 3 0 R >> /XObject << /Im1 4 0 R /Fm1 {form_id} 0 R >> >>"
            f" /Contents {content_id} 0 R >>"
        ).encode("latin-1")
    bodies[form_id] = (
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 %d %d] /Resources << /XObject << /Im1 4 0 R"
        b" >> >> /Length %d >>\nstream\n%s\nendstream"
        % (_PAGE_SIZE, _PAGE_SIZE, len(image_draw), image_draw)
    )
    bodies[2] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {count} >>".encode("latin-1")

    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for number in sorted(bodies):
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, bodies[number])
    xref = len(out)
    size = max(bodies) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        out += b"%010d 00000 n \n" % offsets[number]
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref)
    return bytes(out)
