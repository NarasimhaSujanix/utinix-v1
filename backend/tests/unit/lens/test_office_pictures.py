"""Pictures embedded in PPTX and DOCX files: where each sits, which media part it is, its bytes.

Decks are built with python-pptx and Word files with python-docx or raw XML where a feature
cannot be expressed (anchors, tracked deletions, linked pictures); no binary file is committed.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence
from typing import Any

import pytest
from docx import Document
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Inches

from tests.unit.lens.picture_builder import (
    GIF,
    corrupt_member,
    jpeg_bytes,
    package,
    png_bytes,
    png_header,
    swap_member,
)
from utinix.lens.api import (
    DOCX_MEDIA_TYPE,
    MAX_PICTURES_PER_READ,
    PPTX_MEDIA_TYPE,
    DocumentMeta,
    FailureReason,
    IngestionError,
    ParsedDocument,
    PictureReadPort,
    PictureRef,
    media_part_names,
    office_picture_reader,
)
from utinix.lens.fakes import FakePictureReader
from utinix.lens.internal.extractors import office_pictures
from utinix.lens.internal.extractors.docx import DocxExtractor
from utinix.lens.internal.extractors.office_pictures import (
    PictureUse,
    collect_pictures,
    picture_facts,
)
from utinix.lens.internal.extractors.pptx import PptxExtractor
from utinix.lens.internal.model import Box

PNG = png_bytes(40, 30)
OTHER_PNG = png_bytes(20, 10, shade=7)
JPEG = jpeg_bytes(64, 48)
_NS = (
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)


# ---------------------------------------------------------------------------------- PPTX


def _saved(deck: Any) -> bytes:
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def _pptx(payload: bytes) -> ParsedDocument:
    return PptxExtractor().parse(payload, DocumentMeta(title="", media_type=PPTX_MEDIA_TYPE))


def _slide(deck: Any, title: str) -> Any:
    slide = deck.slides.add_slide(deck.slide_layouts[5])  # title only
    slide.shapes.title.text = title
    return slide


def _text(slide: Any, text: str) -> None:
    slide.shapes.add_textbox(Inches(1), Inches(6), Inches(4), Inches(1)).text_frame.text = text


def _picture(slide: Any, data: bytes = PNG) -> Any:
    return slide.shapes.add_picture(io.BytesIO(data), Inches(1), Inches(2), Inches(4), Inches(3))


def _deck(*, pictures: bool) -> bytes:
    deck = Presentation()
    slide = _slide(deck, "Feeder map")
    _text(slide, "Before the picture")
    if pictures:
        _picture(slide)
    _text(slide, "After the picture")
    slide = _slide(deck, "Second")
    if pictures:
        _picture(slide, OTHER_PNG)
    return _saved(deck)


def test_a_picture_on_a_slide_is_located_and_measured() -> None:
    document = _pptx(_deck(pictures=True))
    assert document.pictures == (
        PictureRef(
            media=1,
            after=2,  # the title and the text box before it
            page=1,
            width=40,
            height=30,
            size_bytes=len(PNG),
            format="png",
            box=Box(1, 0.1, 0.2667, 0.5, 0.6667),
            extent=(Inches(4), Inches(3)),
        ),
        PictureRef(
            media=2,
            after=4,
            page=2,
            width=20,
            height=10,
            size_bytes=len(OTHER_PNG),
            format="png",
            box=Box(2, 0.1, 0.2667, 0.5, 0.6667),
            extent=(Inches(4), Inches(3)),
        ),
    )


def test_pictures_leave_the_text_as_it_was() -> None:
    with_pictures, without = _pptx(_deck(pictures=True)), _pptx(_deck(pictures=False))
    assert with_pictures.blocks == without.blocks
    assert with_pictures.meta == without.meta
    assert without.pictures == ()


def test_the_reader_finds_the_bytes_the_extractor_numbered() -> None:
    payload = _deck(pictures=True)
    first, second = _pptx(payload).pictures
    images = office_picture_reader().read(payload, [second.media, first.media])
    assert [(i.page, i.width, i.height, i.media_type) for i in images] == [
        (2, 20, 10, "image/png"),
        (1, 40, 30, "image/png"),
    ]
    assert [i.data for i in images] == [OTHER_PNG, PNG]


def test_a_grouped_picture_has_no_box() -> None:
    deck = Presentation()
    slide = _slide(deck, "Grouped")
    group = slide.shapes.add_group_shape()
    group.shapes.add_picture(io.BytesIO(PNG), Inches(1), Inches(1), Inches(2), Inches(2))
    (ref,) = _pptx(_saved(deck)).pictures
    assert (ref.media, ref.page, ref.after, ref.format) == (1, 1, 1, "png")
    assert ref.box is None
    assert ref.extent is None


def test_a_picture_on_a_layout_is_not_reported() -> None:
    deck = Presentation()
    layout: Any = deck.slide_layouts[5]
    _, rid = layout.part.get_or_add_image_part(io.BytesIO(PNG))
    logo = (
        f'<p:pic {_NS}><p:nvPicPr><p:cNvPr id="99" name="Logo"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        '<p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
    )
    layout.shapes._spTree.append(parse_xml(logo))
    _slide(deck, "Uses the layout")
    payload = _saved(deck)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert len(media_part_names(archive.namelist())) == 1  # the logo is in the package
    document = _pptx(payload)
    assert [b.text for b in document.blocks] == ["Uses the layout"]
    assert document.pictures == ()


def test_a_picture_repeated_on_three_slides_is_one_reference() -> None:
    deck = Presentation()
    for number in range(3):
        slide = _slide(deck, f"Slide {number + 1}")
        _picture(slide)
    _picture(deck.slides[2])  # twice on one slide is still that one slide
    (ref,) = _pptx(_saved(deck)).pictures
    assert (ref.media, ref.page, ref.after, ref.uses) == (1, 1, 1, 3)


@pytest.mark.parametrize("change", ["rotated", "cropped", "flipped"])
def test_a_turned_or_cropped_picture_keeps_its_size_but_has_no_box(change: str) -> None:
    deck = Presentation()
    shape = _picture(_slide(deck, "Turned"))
    if change == "rotated":
        shape.rotation = 30.0
    elif change == "cropped":
        shape.crop_left = 0.1
    else:
        shape.element.spPr.xfrm.set("flipH", "1")
    (ref,) = _pptx(_saved(deck)).pictures
    assert ref.box is None
    assert ref.extent == (Inches(4), Inches(3))


def test_a_picture_partly_off_the_slide_is_boxed_by_what_shows() -> None:
    deck = Presentation()
    slide = _slide(deck, "Bleed")
    slide.shapes.add_picture(io.BytesIO(PNG), Inches(-1), Inches(0), Inches(6), Inches(3.75))
    (ref,) = _pptx(_saved(deck)).pictures
    assert ref.box == Box(1, 0.0, 0.0, 0.5, 0.5)
    assert ref.extent == (Inches(6), Inches(3.75))


@pytest.mark.parametrize("attribute", ["r:link", "r:embed"])
def test_a_linked_picture_is_ignored(attribute: str) -> None:
    deck = Presentation()
    slide = _slide(deck, "Linked")
    blip = _picture(slide).element.blipFill.find(qn("a:blip"))
    rid = slide.part.relate_to(
        "https://example.invalid/chart.png", RELATIONSHIP_TYPE.IMAGE, is_external=True
    )
    del blip.attrib[qn("r:embed")]
    blip.set(qn(attribute), rid)
    document = _pptx(_saved(deck))
    assert [b.text for b in document.blocks] == ["Linked"]
    assert document.pictures == ()


def test_the_format_is_told_by_the_bytes_not_the_name() -> None:
    payload = _deck(pictures=True)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        first, second = media_part_names(archive.namelist())
    assert first.endswith(".png")
    payload = swap_member(swap_member(payload, first, JPEG), second, GIF)
    photo, other = _pptx(payload).pictures
    assert (photo.format, photo.width, photo.height) == ("jpeg", 64, 48)
    assert (other.format, other.width, other.height) == ("other", 0, 0)
    assert (photo.size_bytes, other.size_bytes) == (len(JPEG), len(GIF))
    assert photo.box is not None  # where it sits does not depend on what it is
    assert other.box is not None


def test_a_deck_of_pictures_alone_still_reports_them() -> None:
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_picture(
        io.BytesIO(PNG), Inches(0), Inches(0)
    )
    document = _pptx(_saved(deck))
    assert document.blocks == ()
    assert [(p.media, p.after, p.page) for p in document.pictures] == [(1, 0, 1)]


# ---------------------------------------------------------------------------------- DOCX

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_DRAWING_NS = (
    f'xmlns:w="{_W}" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"


def _docx(payload: bytes) -> ParsedDocument:
    return DocxExtractor().parse(payload, DocumentMeta(title="", media_type=DOCX_MEDIA_TYPE))


def _blip(rid: str, attribute: str = "r:embed") -> str:
    return (
        "<a:graphic><a:graphicData><pic:pic><pic:blipFill>"
        f'<a:blip {attribute}="{rid}"/></pic:blipFill></pic:pic></a:graphicData></a:graphic>'
    )


def _drawing(rid: str, *, frame: str = "inline", attribute: str = "r:embed") -> str:
    return (
        f'<w:r><w:drawing><wp:{frame}><wp:extent cx="914400" cy="457200"/>'
        f"{_blip(rid, attribute)}</wp:{frame}></w:drawing></w:r>"
    )


def _p(text: str, *runs: str) -> str:
    words = f"<w:r><w:t>{text}</w:t></w:r>" if text else ""
    return f"<w:p>{words}{''.join(runs)}</w:p>"


def _raw_docx(
    body: Sequence[str],
    media: dict[str, bytes],
    relationships: Sequence[tuple[str, str, bool]] | None = None,
) -> bytes:
    """`relationships` are (id, target, external); by default rId1.. point at `media` in order."""
    if relationships is None:
        relationships = [
            (f"rId{n}", name.removeprefix("word/"), False) for n, name in enumerate(media, start=1)
        ]
    rels = "".join(
        f'<Relationship Id="{rid}" Type="{_IMAGE}" Target="{target}" TargetMode="{mode}"/>'
        for rid, target, mode in (
            (rid, target, "External" if external else "Internal")
            for rid, target, external in relationships
        )
    )
    relationships_xml = f'<Relationships xmlns="{_REL_NS}">{rels}</Relationships>'
    document = f"<w:document {_DRAWING_NS}><w:body>{''.join(body)}</w:body></w:document>"
    return package(
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": document.encode(),
            "word/_rels/document.xml.rels": relationships_xml.encode(),
            **media,
        }
    )


def test_inline_and_anchored_pictures_follow_the_paragraph_that_holds_them() -> None:
    payload = _raw_docx(
        [
            _p("Intro"),
            _p("Figure 1 shows the feeder.", _drawing("rId1")),
            _p("Between"),
            _p("", _drawing("rId2", frame="anchor")),  # a picture in a paragraph of its own
            _p("End"),
        ],
        {"word/media/image1.png": PNG, "word/media/image2.jpeg": JPEG},
    )
    document = _docx(payload)
    assert [b.text for b in document.blocks] == [
        "Intro",
        "Figure 1 shows the feeder.",
        "Between",
        "End",
    ]
    assert document.pictures == (
        PictureRef(1, 2, None, 40, 30, len(PNG), "png", None, (914400, 457200)),
        PictureRef(2, 3, None, 64, 48, len(JPEG), "jpeg", None, (914400, 457200)),
    )
    images = office_picture_reader().read(payload, [1, 2])
    assert [(i.data, i.media_type) for i in images] == [(PNG, "image/png"), (JPEG, "image/jpeg")]


def test_a_word_file_that_is_only_a_scan_reaches_ocr_instead_of_reading_as_empty() -> None:
    document: Any = Document()
    document.add_picture(io.BytesIO(PNG))
    parsed = _docx(_saved(document))
    assert parsed.blocks == ()
    (scan,) = parsed.pictures
    assert (scan.media, scan.after, scan.format) == (1, 0, "png")


def test_a_word_file_with_no_text_and_no_picture_is_still_empty() -> None:
    with pytest.raises(IngestionError) as caught:
        _docx(_saved(Document()))
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.EMPTY_DOCUMENT,
        "no_paragraphs",
    )


def test_a_word_file_built_by_python_docx() -> None:
    document: Any = Document()
    document.add_paragraph("Before")
    document.add_paragraph("See the figure").add_run().add_picture(io.BytesIO(PNG))
    document.add_picture(io.BytesIO(PNG))  # the same picture again, in its own paragraph
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Feeder", "Photo"
    table.cell(1, 0).text = "F-7"
    table.cell(1, 1).paragraphs[0].add_run().add_picture(io.BytesIO(OTHER_PNG))
    document.add_paragraph("After")
    parsed = _docx(_saved(document))
    assert [b.text for b in parsed.blocks] == ["Before", "See the figure", "Feeder: F-7", "After"]
    first, in_table = parsed.pictures
    assert (first.media, first.after, first.uses, first.width, first.height) == (1, 2, 2, 40, 30)
    assert first.page is None
    assert first.box is None
    assert first.extent is not None
    # A picture inside a table comes after the table's rows.
    assert (in_table.media, in_table.after, in_table.uses) == (2, 3, 1)


def test_word_pictures_leave_the_text_as_it_was() -> None:
    def build(*, pictures: bool) -> bytes:
        document: Any = Document()
        document.add_heading("Order", level=1)
        run = document.add_paragraph("Clause one").add_run()
        if pictures:
            run.add_picture(io.BytesIO(PNG))
        document.add_paragraph("Clause two")
        return _saved(document)

    with_pictures, without = _docx(build(pictures=True)), _docx(build(pictures=False))
    assert with_pictures.blocks == without.blocks
    assert len(with_pictures.pictures) == 1
    assert without.pictures == ()


def test_word_pictures_that_are_not_shown_or_not_embedded_are_ignored() -> None:
    deleted = f"<w:del>{_drawing('rId1')}</w:del>"
    choice = (
        f"<mc:AlternateContent><mc:Choice>{_drawing('rId2')}</mc:Choice>"
        f"<mc:Fallback>{_drawing('rId1')}</mc:Fallback></mc:AlternateContent>"
    )
    payload = _raw_docx(
        [
            _p("Deleted", deleted),
            _p("Linked by r:link", _drawing("rId1", attribute="r:link")),
            _p("Linked by an external target", _drawing("rId3")),
            _p("Dangling", _drawing("rId9")),
            _p("Outside the media folder", _drawing("rId4")),
            _p("Shown", choice),
        ],
        {"word/media/image1.png": PNG, "word/media/image2.png": OTHER_PNG},
        [
            ("rId1", "media/image1.png", False),
            ("rId2", "/word/media/image2.png", False),  # from the package root
            ("rId3", "https://example.invalid/media/image1.png", True),
            ("rId4", "../media/image1.png", False),
        ],
    )
    document = _docx(payload)
    assert len(document.blocks) == 6
    assert [(p.media, p.after, p.uses) for p in document.pictures] == [(2, 6, 1)]


def test_a_picture_in_a_text_box_follows_the_text_of_the_box() -> None:
    box = (
        "<w:r><w:drawing><wp:anchor><a:graphic><a:graphicData><w:txbxContent>"
        f"{_p('Inside the box', _drawing('rId1'))}"
        "</w:txbxContent></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>"
    )
    payload = _raw_docx([_p("Anchor", box), _p("End")], {"word/media/image1.png": PNG})
    document = _docx(payload)
    assert [b.text for b in document.blocks] == ["Anchor", "Inside the box", "End"]
    assert [(p.media, p.after, p.uses) for p in document.pictures] == [(1, 2, 1)]


def test_two_pictures_in_one_drawing_have_no_size_of_their_own() -> None:
    both = (
        '<w:r><w:drawing><wp:inline><wp:extent cx="914400" cy="457200"/>'
        f"{_blip('rId1')}{_blip('rId2')}</wp:inline></w:drawing></w:r>"
    )
    payload = _raw_docx(
        [_p("Canvas", both)], {"word/media/image1.png": PNG, "word/media/image2.png": OTHER_PNG}
    )
    assert [(p.media, p.extent) for p in _docx(payload).pictures] == [(1, None), (2, None)]


@pytest.mark.parametrize(
    ("damage", "left"),
    [("picture", [2]), ("relationships stream", []), ("relationships xml", [])],
)
def test_a_broken_picture_or_relationships_part_costs_only_the_pictures(
    damage: str, left: list[int]
) -> None:
    payload = _raw_docx(
        [_p("One", _drawing("rId1")), _p("Two", _drawing("rId2"))],
        {"word/media/image1.png": PNG * 20, "word/media/image2.png": OTHER_PNG},
    )
    relationships = "word/_rels/document.xml.rels"
    if damage == "picture":
        damaged = corrupt_member(payload, "word/media/image1.png")
    elif damage == "relationships stream":
        damaged = corrupt_member(payload, relationships)
    else:
        damaged = swap_member(payload, relationships, b"<not-xml")
    whole, broken = _docx(payload), _docx(damaged)
    assert broken.blocks == whole.blocks
    assert [p.media for p in whole.pictures] == [1, 2]
    assert [p.media for p in broken.pictures] == left


# ---------------------------------------------------------------- numbering and collecting


def test_media_parts_are_numbered_in_one_sorted_order() -> None:
    names = [
        "word/media/image2.png",
        "word/document.xml",
        "word/media/image10.png",
        "word/media/image1.png",
        "word/media/image1.png",  # listed twice in the directory: one part
        "word/media/sub/image0.png",  # not a media part: only the folder's own files are
        "word/media/",
        "ppt/mediator/image0.png",
        "xl/media/image0.png",
    ]
    assert media_part_names(names) == (
        "word/media/image1.png",
        "word/media/image10.png",
        "word/media/image2.png",
    )
    assert media_part_names(reversed(names)) == media_part_names(names)
    assert media_part_names(["ppt/media/b.jpeg", "ppt/media/a.png"]) == (
        "ppt/media/a.png",
        "ppt/media/b.jpeg",
    )


@pytest.mark.parametrize(
    ("head", "facts"),
    [
        (PNG, ("png", 40, 30)),
        (PNG[:24], ("png", 40, 30)),
        (PNG[:20], ("png", 0, 0)),
        (png_header(0, 30), ("png", 0, 0)),
        (png_header(2**31, 30), ("png", 0, 0)),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 30, ("png", 0, 0)),
        (JPEG, ("jpeg", 64, 48)),
        (jpeg_bytes(64, 48, padding=60_000), ("jpeg", 64, 48)),
        (jpeg_bytes(64, 48, padding=60_000)[:1000], ("jpeg", 0, 0)),
        (b"\xff\xd8\xff\xd9", ("jpeg", 0, 0)),
        (jpeg_bytes(0, 48), ("jpeg", 0, 0)),
        (GIF, ("other", 0, 0)),
        (b"", ("other", 0, 0)),
        (b"<svg/>", ("other", 0, 0)),
    ],
)
def test_format_and_size_come_from_the_header(head: bytes, facts: tuple[str, int, int]) -> None:
    assert picture_facts(head) == facts


def test_collecting_never_raises_and_drops_what_it_cannot_describe() -> None:
    payload = package({"ppt/media/a.png": PNG, "ppt/media/b.png": OTHER_PNG, "ppt/x.xml": b"<x/>"})
    uses = [
        PictureUse("ppt/media/b.png", 0, 1, Box(2, 0.1, 0.1, 0.2, 0.2), (0, 5)),
        PictureUse("ppt/x.xml", 0, 1),  # not a media part
        PictureUse("ppt/media/missing.png", 0, 1),
        PictureUse("ppt/media/a.png", -1, 1),  # nonsense from a caller is dropped, not raised
        PictureUse("ppt/media/a.png", 1, 0),
        PictureUse("ppt/media/a.png", 3, 2),
        PictureUse("ppt/media/b.png", 4, 2),
    ]
    assert collect_pictures(payload, uses) == (
        # A box on another page than the use, or an empty extent, is dropped from the reference.
        PictureRef(2, 0, 1, 20, 10, len(OTHER_PNG), "png", None, None, uses=2),
        PictureRef(1, 3, 2, 40, 30, len(PNG), "png"),
    )
    assert collect_pictures(b"not a zip", uses) == ()
    assert collect_pictures(payload, []) == ()
    assert collect_pictures(corrupt_member(payload, "ppt/media/a.png"), uses) == (
        PictureRef(2, 0, 1, 20, 10, len(OTHER_PNG), "png", None, None, uses=2),
    )


def test_references_stop_at_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(office_pictures, "MAX_PICTURE_REFS", 2)
    parts = {f"ppt/media/image{n}.png": png_bytes(4, 4, shade=n) for n in range(1, 5)}
    uses = [PictureUse(name, n, n + 1) for n, name in enumerate(parts)]
    assert [p.media for p in collect_pictures(package(parts), uses)] == [1, 2]


@pytest.mark.parametrize(
    "fields",
    [
        {"media": 0},
        {"after": -1},
        {"page": 0},
        {"uses": 0},
        {"width": -1, "height": 4},
        {"width": 4, "height": 0},  # a size is known in both directions or in neither
        {"size_bytes": -1},
        {"format": "gif"},
        {"box": Box(1, 0.1, 0.1, 0.2, 0.2)},  # a box needs a page
        {"page": 2, "box": Box(1, 0.1, 0.1, 0.2, 0.2)},
        {"extent": (0, 5)},
        {"extent": (5,)},
    ],
)
def test_an_impossible_reference_cannot_be_built(fields: dict[str, Any]) -> None:
    values: dict[str, Any] = {"media": 1, "after": 0, **fields}
    with pytest.raises(ValueError, match="invalid picture reference"):
        PictureRef(**values)


# ---------------------------------------------------------------------- the reader's caps


def _refused(payload: bytes, ids: Sequence[int]) -> tuple[FailureReason, str]:
    with pytest.raises(IngestionError) as caught:
        office_picture_reader().read(payload, ids)
    return caught.value.reason, caught.value.detail_code


_PARTS = {
    "ppt/media/image1.png": PNG,
    "ppt/media/image2.jpeg": JPEG,
    "ppt/media/image3.gif": GIF,
    "ppt/media/image4.png": png_header(10_000, 8_001),  # just over 80,000,000 pixels
    "ppt/media/image5.png": png_header(10_000, 8_000),
    "ppt/media/image6.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 40,
    "ppt/media/image7.jpeg": b"\xff\xd8\xff\xd9",
}


def test_the_reader_returns_the_parts_bytes_unchanged() -> None:
    images = office_picture_reader().read(package(_PARTS), [5, 2, 1, 1])
    assert [i.page for i in images] == [5, 2, 1, 1]
    assert [i.data for i in images] == [_PARTS["ppt/media/image5.png"], JPEG, PNG, PNG]
    assert (images[0].width, images[0].height) == (10_000, 8_000)
    assert office_picture_reader().read(package(_PARTS), []) == ()


@pytest.mark.parametrize(
    ("ids", "outcome"),
    [
        ([0], (FailureReason.EXTRACTION_FAILED, "picture_missing")),
        ([8], (FailureReason.EXTRACTION_FAILED, "picture_missing")),
        ([1, -1], (FailureReason.EXTRACTION_FAILED, "picture_missing")),
        ([3], (FailureReason.UNSUPPORTED_TYPE, "picture_format")),
        ([4], (FailureReason.TOO_LARGE, "picture_pixel_cap")),
        ([6], (FailureReason.CORRUPT, "picture_header")),
        ([7], (FailureReason.CORRUPT, "picture_header")),
        ([1] * (MAX_PICTURES_PER_READ + 1), (FailureReason.TOO_LARGE, "picture_count_cap")),
    ],
)
def test_the_reader_refuses_with_a_typed_failure(
    ids: list[int], outcome: tuple[FailureReason, str]
) -> None:
    assert _refused(package(_PARTS), ids) == outcome


def test_the_reader_refuses_a_broken_package() -> None:
    payload = package(_PARTS)
    assert _refused(b"not a zip", [1]) == (FailureReason.CORRUPT, "picture_package_invalid")
    assert _refused(package({"word/document.xml": b"<x/>"}), [1])[1] == "picture_missing"
    big = package({"ppt/media/image1.png": PNG * 20})
    assert _refused(corrupt_member(big, "ppt/media/image1.png"), [1]) == (
        FailureReason.CORRUPT,
        "picture_unreadable",
    )
    assert len(office_picture_reader().read(payload, [1] * MAX_PICTURES_PER_READ)) == 16


def test_the_reader_caps_one_picture_and_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = package({"ppt/media/a.png": PNG, "ppt/media/b.png": PNG + b"\x00"})
    monkeypatch.setattr(office_pictures, "MAX_PICTURE_BYTES", len(PNG))
    assert len(office_picture_reader().read(payload, [1])) == 1
    assert _refused(payload, [2]) == (FailureReason.TOO_LARGE, "picture_byte_cap")
    monkeypatch.setattr(office_pictures, "MAX_PICTURE_BATCH_BYTES", 2 * len(PNG))
    assert len(office_picture_reader().read(payload, [1, 1])) == 2
    assert _refused(payload, [1, 1, 1]) == (FailureReason.TOO_LARGE, "picture_batch_cap")


# ------------------------------------------------------------------------------ the fake


async def test_the_fake_reader_answers_like_the_port() -> None:
    reader = FakePictureReader(width=320, height=200, picture_count=5)
    assert isinstance(reader, PictureReadPort)
    images = await reader.read(b"any", [3, 1])
    assert [(i.page, i.width, i.height, i.media_type) for i in images] == [
        (3, 320, 200, "image/png"),
        (1, 320, 200, "image/png"),
    ]
    assert reader.calls == [(3, 1)]
    assert await reader.read(b"any", []) == ()


async def test_the_fake_reader_refuses_what_the_real_one_refuses() -> None:
    refusal = IngestionError(FailureReason.UNSUPPORTED_TYPE, "picture_format")
    reader = FakePictureReader(picture_count=5, failing={2: refusal})
    for ids, detail in (
        ([6], "picture_missing"),
        ([0], "picture_missing"),
        ([1] * (MAX_PICTURES_PER_READ + 1), "picture_count_cap"),
        ([1, 2], "picture_format"),
    ):
        with pytest.raises(IngestionError) as caught:
            await reader.read(b"any", ids)
        assert caught.value.detail_code == detail
    assert len(reader.calls) == 4
    assert len(await reader.read(b"any", [1] * MAX_PICTURES_PER_READ)) == MAX_PICTURES_PER_READ
