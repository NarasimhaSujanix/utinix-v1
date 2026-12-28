"""Builds minimal PDFs in memory for tests, so no binary fixture is committed."""

from __future__ import annotations

from collections.abc import Sequence

_PAGE_SIZE = 200
_IMAGE_STREAM = b"\x80"


def _text_content(text: str) -> bytes:
    """One `Tj` per line of `text`, 14 points apart, starting 100 points up the page."""
    shows = " 0 -14 Td ".join(
        "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj"
        for line in text.split("\n")
    )
    return f"BT /F1 12 Tf 20 100 Td {shows} ET".encode("latin-1")


def _paths_content(count: int) -> bytes:
    """`count` small filled squares: text converted to outlines is drawn like this."""
    return " ".join(
        f"{10 + i % 15 * 10} {10 + i // 15 * 10} 6 6 re f" for i in range(count)
    ).encode("latin-1")


def minimal_pdf(  # noqa: PLR0913 - one switch per page property a test varies
    pages: Sequence[str | int | None],
    *,
    form_cms: Sequence[str] = (),
    font: str = "Helvetica",
    rotate: int = 0,
    mediabox: tuple[int, int, int, int] = (0, 0, _PAGE_SIZE, _PAGE_SIZE),
    cropbox: tuple[int, int, int, int] | None = None,
) -> bytes:
    """A `str` page draws that text in `font` (a base-14 name, so nothing is embedded; a legacy
    Hindi font name works too); an `int` page draws that many filled squares (outlined text);
    `None` draws a full-page grey image.

    With `form_cms`, a `None` page instead draws the 1x1 image through a chain of Form XObjects:
    the page places form 1 with `form_cms[0]` as its `cm`, form k places form k+1 with
    `form_cms[k]`, and the last form draws the image unscaled.
    """
    count = len(pages)
    first_form = 5 + 2 * count
    image_draw = f"q {_PAGE_SIZE} 0 0 {_PAGE_SIZE} 0 0 cm /Im1 Do Q".encode("latin-1")
    form_draw = f"q {form_cms[0]} cm /Fm{first_form} Do Q".encode("latin-1") if form_cms else b""
    # Objects: 1 catalog, 2 page tree, 3 font, 4 image, a page and a content per page, forms.
    bodies: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} >>".encode("latin-1"),
        4: (
            b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray"
            b" /BitsPerComponent 8 /Length %d >>\nstream\n%s\nendstream"
            % (len(_IMAGE_STREAM), _IMAGE_STREAM)
        ),
    }
    xobjects = f"/Im1 4 0 R /Fm{first_form} {first_form} 0 R" if form_cms else "/Im1 4 0 R"
    kids: list[str] = []
    for index, page in enumerate(pages):
        page_id, content_id = 5 + 2 * index, 6 + 2 * index
        kids.append(f"{page_id} 0 R")
        if page is None:
            stream = form_draw or image_draw
        elif isinstance(page, int):
            stream = _paths_content(page)
        else:
            stream = _text_content(page)
        bodies[content_id] = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)
        bodies[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [{' '.join(map(str, mediabox))}]"
            f" /Rotate {rotate}"
            + (f" /CropBox [{' '.join(map(str, cropbox))}]" if cropbox else "")
            + f" /Resources << /Font << /F1 3 0 R >> /XObject << {xobjects} >> >>"
            f" /Contents {content_id} 0 R >>"
        ).encode("latin-1")
    for depth in range(len(form_cms)):
        form_id, inner = first_form + depth, first_form + depth + 1
        if depth + 1 < len(form_cms):
            draw = f"q {form_cms[depth + 1]} cm /Fm{inner} Do Q"
            resources = f"/Fm{inner} {inner} 0 R"
        else:
            draw, resources = "/Im1 Do", "/Im1 4 0 R"
        bodies[form_id] = (
            f"<< /Type /XObject /Subtype /Form /BBox [0 0 {_PAGE_SIZE} {_PAGE_SIZE}]"
            f" /Resources << /XObject << {resources} >> >> /Length {len(draw)} >>\n"
            f"stream\n{draw}\nendstream"
        ).encode("latin-1")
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
