"""XML records for chat-attached documents (KN-06).

XML is read with a real parser, not the HTML parser, so CDATA, namespaces and the declared
encoding behave. The shapes it keeps apart:

- An element whose children are short leaves is one record, a single ``TABLE`` block
  ``cons: Domestic | units: 120 | amount: 450``, so adjacent values never run together
  (``120450``) and each value keeps its label.
- ``<field name="X">Y</field>`` and ``<item key="X" value="Y"/>`` name a value by attribute.
- A title or heading element becomes a ``HEADING`` and the breadcrumb for what follows.
- A long leaf, or mixed content (text with inline elements), is a ``PARAGRAPH``.

Load-bearing details:

- Entity declarations are refused (``UNSUPPORTED_TYPE``, ``xml_entity_declaration``), as are
  external references: no billion-laughs or XXE expansion ever happens. A plain DOCTYPE with
  no declarations (XHTML) is accepted. defusedxml does the refusing; the typed failure is the
  only thing that leaves this module.
- XML that is not well-formed, and XHTML, is read by the HTML parser in ``text``. That parser
  expands no entity, so a document that is malformed before its entity declaration is indexed
  as text with nothing expanded; the refusal above applies only to documents that parse as XML.
  This module owns ``application/xml`` outright (``TextExtractor`` does not claim it).
- A declared encoding Python does not know is a typed ``CORRUPT`` (``xml_unknown_encoding``).
- Depth and rendered size are bounded (``MAX_XML_DEPTH``; ``rows.output_limit``), each a
  typed ``TOO_LARGE``.
- Identifier masking is not done here: shield masks the ``label: value`` text afterwards.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError
from defusedxml.ElementTree import fromstring as _parse_xml  # safe against entity bombs

from utinix.lens.internal.extractors.rows import output_limit, render_row
from utinix.lens.internal.extractors.text import DEFAULT_MAX_BYTES, TextExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element

_CLAIMED = frozenset({"application/xml"})

MAX_XML_DEPTH = 64
_HEADINGS = frozenset({"title", "heading", "head", "h1", "h2", "h3", "h4", "h5", "h6"})
_LONG_VALUE = 120  # a leaf longer than this is prose, not a field of a record
_NAME_KEYS = ("key", "name", "field", "label")
_VALUE_KEYS = ("value", "val")


def _local(tag: object) -> str:
    """The tag without its namespace; empty for a comment or processing instruction."""
    return str(tag).rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _squash(text: str | None) -> str:
    return " ".join((text or "").split())


def _mixed(element: Element) -> bool:
    """Text interleaved with child elements: prose with inline markup, not a record."""
    return (bool(_squash(element.text)) and len(element) > 0) or any(
        _squash(child.tail) for child in element
    )


def _named(element: Element, text: str) -> tuple[str, str] | None:
    """A leaf named by an attribute (name/key/label/field; value/val, else its text)."""
    if len(element):
        return None
    attrs = {_local(k).lower(): _squash(v) for k, v in element.attrib.items()}
    name = next((attrs[k] for k in _NAME_KEYS if attrs.get(k)), "")
    value = next((attrs[k] for k in _VALUE_KEYS if attrs.get(k)), "") or text
    return (name, value) if name and value and len(value) <= _LONG_VALUE else None


class _Walker:
    def __init__(self, limit: int) -> None:
        self.blocks: list[Block] = []
        self._limit = limit
        self._rendered = 0

    def _add(self, kind: BlockKind, text: str, path: tuple[str, ...]) -> None:
        self._rendered += len(text)
        if self._rendered > self._limit:
            raise IngestionError(FailureReason.TOO_LARGE, "xml_output_too_large")
        self.blocks.append(Block(kind=kind, text=text, path=path))

    def _flush(self, record: list[tuple[str, str]], path: tuple[str, ...]) -> None:
        if record:
            line = render_row([k for k, _ in record], [v for _, v in record])
            if line:
                self._add(BlockKind.TABLE, line, path)
            record.clear()

    def walk(self, element: Element, path: tuple[str, ...], depth: int) -> None:
        if depth > MAX_XML_DEPTH:
            raise IngestionError(FailureReason.TOO_LARGE, "xml_too_deep")
        if _mixed(element):
            text = _squash("".join(element.itertext()))
            if text:
                self._add(BlockKind.PARAGRAPH, text, path)
            return
        record = [(_local(k), _squash(v)) for k, v in element.attrib.items() if v.strip()]
        own = _squash(element.text)
        if own:
            record.append((_local(element.tag), own))
        here = path
        for child in element:
            tag = _local(child.tag)
            if not tag:
                continue
            if len(child) and not _mixed(child):
                self._flush(record, here)
                self.walk(child, (*here, tag), depth + 1)
                continue
            value = _squash("".join(child.itertext()))
            named = _named(child, value)
            if named is not None:
                record.append(named)
                continue
            attrs = [
                (f"{tag} {_local(k)}", _squash(v)) for k, v in child.attrib.items() if v.strip()
            ]
            if tag.lower() in _HEADINGS and value:
                self._flush(record, here)
                here = (*path, value)
                self._add(BlockKind.HEADING, value, here)
            elif len(value) > _LONG_VALUE or (len(child) and value):
                self._flush(record, here)
                self._add(BlockKind.PARAGRAPH, value, here)
            elif value:
                record.append((tag, value))
            record.extend(attrs)
        self._flush(record, here)


class XmlExtractor:
    """Handles ``application/xml``: records and sections, never expanded entities."""

    def __init__(self, *, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self._max_bytes = max_bytes

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        if len(payload) > self._max_bytes:
            raise IngestionError(FailureReason.TOO_LARGE, "byte_cap_exceeded")
        try:
            root = _parse_xml(payload, forbid_dtd=False, forbid_entities=True, forbid_external=True)
        except DefusedXmlException as error:
            raise IngestionError(
                FailureReason.UNSUPPORTED_TYPE, "xml_entity_declaration"
            ) from error
        except LookupError as error:  # an unknown encoding in the XML declaration
            raise IngestionError(FailureReason.CORRUPT, "xml_unknown_encoding") from error
        except ParseError:
            return TextExtractor(self._max_bytes).parse(payload, meta)
        if _local(root.tag).lower() == "html":
            return TextExtractor(self._max_bytes).parse(payload, meta)
        walker = _Walker(output_limit(len(payload)))
        walker.walk(root, (), 0)
        if not walker.blocks:
            raise IngestionError(FailureReason.EMPTY_DOCUMENT, "xml_no_text")
        return ParsedDocument(meta=meta, blocks=tuple(walker.blocks))
