"""DOCX text extraction for chat-attached documents (ADR 0023).

Covers modern Office XML (``.docx``) only; legacy ``.doc`` (Word 97-2003 binary) is out of
scope. This module opens the ZIP and parses its XML parts under size caps with defusedxml;
`docx_reader` turns the body into blocks (headings with clause-aware breadcrumbs, paragraphs,
list items with Word's automatic numbers, one ``TABLE`` block per row as ``header: value``).
It runs before Docling, which drops Word's numbering.

Load-bearing details:

- Size cap on the expanded ``word/document.xml``. A ZIP bomb could present as a few-KB docx
  whose inner XML explodes to many GB; we read with a bounded limit and quarantine beyond it
  rather than letting the parser allocate unboundedly.
- No metadata (``docProps/core.xml``) is read into ``DocumentMeta.title``: the author's own
  Title field routinely carries a path or a person's name (I-1). The caller-supplied
  (masked) filename stays as the title.
- Hyperlinks and inline images lose their URLs and binary payloads: only text runs reach
  the output. A link's text content is kept.
- Embedded pictures are reported as `PictureRef`s (which media part, after which block) so the
  pipeline can send them to OCR. That is optional data: an unreadable relationships part or a
  broken picture costs the pictures and never the text. Linked pictures are ignored (no fetch).
"""

from __future__ import annotations

import posixpath
import zipfile
import zlib
from io import BytesIO
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as _parse_xml  # safe against entity bombs

from utinix.lens.internal.extractors.docx_numbering import DocxNumbering
from utinix.lens.internal.extractors.docx_reader import DocxReader, read_styles
from utinix.lens.internal.extractors.office_pictures import PictureUse, collect_pictures
from utinix.lens.internal.extractors.rows import output_limit
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import DocumentMeta, ParsedDocument

_CLAIMED = frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"})
_BODY = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}body"
_RELATIONSHIPS = "word/_rels/document.xml.rels"
_RELATIONSHIP = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"

# How big the inner XML is allowed to grow after inflation. 32 MiB is well above a realistic
# attachment (the port's cap is 20 MiB of ZIP), and well below the hundreds of MB a ZIP bomb
# needs to be dangerous. Styles and numbering are small parts and get a smaller cap.
MAX_DOCUMENT_XML_BYTES = 32 * 1024 * 1024
_MAX_SIDE_PART_BYTES = 8 * 1024 * 1024


def _read_part(zf: zipfile.ZipFile, name: str, cap: int, *, required: bool) -> Element | None:
    """One XML part, inflated at most `cap` bytes (the declared size is not trusted) and parsed
    with defusedxml. An absent optional part is None."""
    try:
        with zf.open(name) as member:
            data = member.read(cap + 1)
    except KeyError as error:
        if required:
            raise IngestionError(FailureReason.CORRUPT, "docx_missing_body") from error
        return None
    except (zlib.error, NotImplementedError, OverflowError) as error:
        # a damaged deflate stream, an unsupported compression method or an absurd size field
        # (NotImplementedError is a RuntimeError, so it must be caught before the next clause)
        raise IngestionError(FailureReason.CORRUPT, "docx_bad_member") from error
    except RuntimeError as error:  # zipfile raises it for an encrypted member (password needed)
        raise IngestionError(FailureReason.ENCRYPTED, "docx_encrypted") from error
    if len(data) > cap:
        raise IngestionError(FailureReason.TOO_LARGE, "docx_xml_cap_exceeded")
    try:
        return _parse_xml(data)
    except (ParseError, DefusedXmlException) as error:
        raise IngestionError(FailureReason.CORRUPT, "docx_bad_xml") from error


def _picture_members(zf: zipfile.ZipFile) -> dict[str, str]:
    """Relationship id -> zip member, for each image the body embeds. Empty when the
    relationships part is absent or cannot be read: pictures are optional, the text is not."""
    try:
        root = _read_part(zf, _RELATIONSHIPS, _MAX_SIDE_PART_BYTES, required=False)
    except (IngestionError, zipfile.BadZipFile, zipfile.LargeZipFile, EOFError):
        return {}
    members: dict[str, str] = {}
    for node in root.iter(_RELATIONSHIP) if root is not None else ():
        rid, target, kind = node.get("Id"), node.get("Target"), node.get("Type") or ""
        if rid and target and kind.endswith("/image") and node.get("TargetMode") != "External":
            # Relative to the part's folder (`word/`) unless it starts at the package root.
            members[rid] = posixpath.normpath(posixpath.join("/word", target)).lstrip("/")
    return members


class DocxExtractor:
    """Handles ``application/vnd.openxmlformats-officedocument.wordprocessingml.document``."""

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        try:
            with zipfile.ZipFile(BytesIO(payload)) as zf:
                root = _read_part(zf, "word/document.xml", MAX_DOCUMENT_XML_BYTES, required=True)
                styles = _read_part(zf, "word/styles.xml", _MAX_SIDE_PART_BYTES, required=False)
                numbering = _read_part(
                    zf, "word/numbering.xml", _MAX_SIDE_PART_BYTES, required=False
                )
                members = _picture_members(zf)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError) as error:
            raise IngestionError(FailureReason.CORRUPT, "docx_bad_zip") from error
        body = root.find(_BODY) if root is not None else None
        if body is None:
            raise IngestionError(FailureReason.CORRUPT, "docx_missing_body")
        reader = DocxReader(
            read_styles(styles),
            DocxNumbering.from_element(numbering),
            limit=output_limit(len(payload)),
        )
        blocks = reader.read(body)
        uses = [
            PictureUse(members[rid], after, extent=extent)
            for rid, after, extent in reader.pictures
            if rid in members
        ]
        if not blocks and not uses:
            # With pictures the file goes on: a Word file that is only scans is read by OCR.
            raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_paragraphs")
        return ParsedDocument(
            meta=meta, blocks=tuple(blocks), pictures=collect_pictures(payload, uses)
        )
