"""Text, Markdown, HTML and XML, including bytes that do not decode cleanly."""

from __future__ import annotations

import pytest

from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta


def _meta(media_type: str) -> DocumentMeta:
    return DocumentMeta(title="t", media_type=media_type)


def test_plain_text_becomes_paragraph_blocks() -> None:
    doc = TextExtractor().parse(b"alpha\n\nbeta", _meta("text/plain"))
    assert [block.text for block in doc.blocks] == ["alpha", "beta"]


def test_markdown_headings_become_heading_blocks_with_a_breadcrumb() -> None:
    doc = TextExtractor().parse(b"# Tariff\n\nbody text", _meta("text/markdown"))
    assert doc.blocks[0].kind is BlockKind.HEADING
    assert doc.blocks[1].path == ("Tariff",)


def test_markdown_nests_breadcrumbs_by_heading_depth() -> None:
    source = b"# Order\n\n## Section 3\n\nthe clause body"
    doc = TextExtractor().parse(source, _meta("text/markdown"))
    assert doc.blocks[-1].path == ("Order", "Section 3")


def test_a_deeper_heading_replaces_a_sibling_not_its_parent() -> None:
    source = b"# Order\n\n## Three\n\nbody three\n\n## Four\n\nbody four"
    doc = TextExtractor().parse(source, _meta("text/markdown"))
    assert doc.blocks[-1].path == ("Order", "Four")


def test_html_tags_are_stripped() -> None:
    doc = TextExtractor().parse(b"<p>hello <b>world</b></p>", _meta("text/html"))
    assert doc.text() == "hello world"


def test_html_script_and_style_contents_are_dropped() -> None:
    source = b"<style>p{color:red}</style><p>real text</p><script>alert(1)</script>"
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert doc.text() == "real text"


def test_html_headings_become_heading_blocks() -> None:
    doc = TextExtractor().parse(b"<h1>Tariff</h1><p>body</p>", _meta("text/html"))
    assert doc.blocks[0].kind is BlockKind.HEADING
    assert doc.blocks[1].path == ("Tariff",)


def test_a_utf8_bom_is_not_part_of_the_text() -> None:
    assert TextExtractor().parse(b"\xef\xbb\xbfalpha", _meta("text/plain")).text() == "alpha"


def test_utf16_is_decoded_by_its_bom() -> None:
    assert TextExtractor().parse("alpha".encode("utf-16"), _meta("text/plain")).text() == "alpha"


def test_cp1252_bytes_are_recovered_rather_than_mojibaked() -> None:
    doc = TextExtractor().parse(b"caf\xe9 tariff", _meta("text/plain"))
    assert doc.text() == "café tariff"


def test_undecodable_bytes_raise_a_typed_failure_not_unicodedecodeerror() -> None:
    with pytest.raises(IngestionError) as caught:
        TextExtractor().parse(b"\x81\x8d\x8f\x90\x9d", _meta("text/plain"))
    assert caught.value.reason is FailureReason.UNDECODABLE


def test_an_empty_payload_parses_to_an_empty_document() -> None:
    assert TextExtractor().parse(b"", _meta("text/plain")).is_empty()


def test_the_extractor_claims_the_four_text_types() -> None:
    assert TextExtractor().media_types == frozenset(
        {"text/plain", "text/markdown", "text/html", "application/xml"}
    )
