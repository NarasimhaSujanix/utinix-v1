"""XML and JSON records as label/value rows (KN-06).

XML: an element of short leaves is one row, so values never run together; CDATA and titles
survive; entity declarations are refused as a typed failure and never fall through to a
parser that would index the bytes. JSON: a root array of objects is one row per record, and
deep, invalid and very large input are typed outcomes, never a crash.
"""

from __future__ import annotations

import json

import pytest

from utinix.lens.api import default_registry
from utinix.lens.fakes import FakeMask
from utinix.lens.internal.chunks import chunk_document
from utinix.lens.internal.extractors import jsondoc
from utinix.lens.internal.extractors.jsondoc import JsonExtractor
from utinix.lens.internal.extractors.xml import MAX_XML_DEPTH, XmlExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta, ParsedDocument, as_masked


def _meta(media: str) -> DocumentMeta:
    return DocumentMeta(title="doc", media_type=media)


def _xml(source: bytes) -> ParsedDocument:
    return XmlExtractor().parse(source, _meta("application/xml"))


def _json(source: bytes) -> ParsedDocument:
    return JsonExtractor().parse(source, _meta("application/json"))


def test_xml_elements_are_separated_and_cdata_and_titles_kept() -> None:
    rows = _xml(
        b"""<?xml version="1.0"?><rows>
        <row><cons>Domestic</cons><units>120</units><amount>450</amount></row>
        <row><cons>Commercial</cons><units>80</units><amount>900</amount></row></rows>"""
    )
    texts = [b.text for b in rows.blocks]
    assert "cons: Domestic | units: 120 | amount: 450" in texts
    assert "cons: Commercial | units: 80 | amount: 900" in texts
    assert not any("120450" in t for t in texts)
    assert all(b.kind is BlockKind.TABLE for b in rows.blocks)

    notice = _xml(
        b"""<?xml version="1.0"?><notice><title>Outage</title>
        <body><![CDATA[Supply will be interrupted on 12.06.2024 from 10 AM to 2 PM.]]></body>
        <p>Read <b>this</b> notice carefully.</p></notice>"""
    )
    kinds = [(b.kind, b.text) for b in notice.blocks]
    assert (BlockKind.HEADING, "Outage") in kinds
    assert any("Supply will be interrupted on 12.06.2024" in t for _, t in kinds)
    assert (BlockKind.PARAGRAPH, "Read this notice carefully.") in kinds


def test_xml_named_fields_and_the_text_fallbacks() -> None:
    named = _xml(b'<r><field name="consumer_no">1234</field><item key="zone" value="N"/></r>')
    assert [b.text for b in named.blocks] == ["consumer_no: 1234 | zone: N"]
    # not well-formed, and XHTML, go to the HTML parser rather than failing
    broken = _xml(b"<p>Tariff <b>applies</p>")
    assert any("Tariff" in b.text for b in broken.blocks)
    xhtml = _xml(b"<html><body><h1>Supply Code</h1><p>Fees apply.</p></body></html>")
    assert (BlockKind.HEADING, "Supply Code") in [(b.kind, b.text) for b in xhtml.blocks]


def test_xml_entity_declarations_are_refused() -> None:
    laughs = (
        b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa">'
        b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><l>&b;</l>'
    )
    with pytest.raises(IngestionError) as caught:
        _xml(laughs)
    assert caught.value.reason is FailureReason.UNSUPPORTED_TYPE
    assert caught.value.detail_code == "xml_entity_declaration"
    xxe = b'<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]><d>&x;</d>'
    with pytest.raises(IngestionError) as external:
        _xml(xxe)
    assert external.value.detail_code == "xml_entity_declaration"
    # the refusal is final: no other handler claims application/xml to index the same bytes
    assert [type(e) for e in default_registry().resolve("application/xml")] == [XmlExtractor]


def test_xml_deep_and_empty_are_typed() -> None:
    deep = b"<a>" * (MAX_XML_DEPTH + 5) + b"x" + b"</a>" * (MAX_XML_DEPTH + 5)
    with pytest.raises(IngestionError) as too_deep:
        _xml(deep)
    assert too_deep.value.reason is FailureReason.TOO_LARGE
    assert too_deep.value.detail_code == "xml_too_deep"
    with pytest.raises(IngestionError) as empty:
        _xml(b"<a><b/></a>")
    assert empty.value.reason is FailureReason.EMPTY_DOCUMENT
    with pytest.raises(IngestionError) as big:
        XmlExtractor(max_bytes=10).parse(b"<a>" + b"x" * 20 + b"</a>", _meta("application/xml"))
    assert big.value.detail_code == "byte_cap_exceeded"


def test_json_array_root_records() -> None:
    doc = _json(
        json.dumps(
            [
                {"office": "Kukatpally", "phone": "9876543210", "tags": {"zone": "N"}},
                {"office": "Ameerpet", "hours": "9-5", "closed": None},
            ]
        ).encode()
    )
    rows = [b.text for b in doc.blocks if b.kind is BlockKind.TABLE]
    assert rows == [
        "office: Kukatpally | phone: 9876543210",
        "office: Ameerpet | hours: 9-5",
    ]
    nested = [b for b in doc.blocks if b.kind is BlockKind.PARAGRAPH]
    assert [(b.text, b.path) for b in nested] == [("0.tags.zone: N", ("0", "tags", "zone"))]


def test_json_deep_invalid_and_huge() -> None:
    with pytest.raises(IngestionError) as deep:
        _json(b'{"a":' * 100 + b"1" + b"}" * 100)
    assert (deep.value.reason, deep.value.detail_code) == (FailureReason.TOO_LARGE, "json_too_deep")
    with pytest.raises(IngestionError) as very_deep:
        _json(b"[" * 200_000 + b"]" * 200_000)
    assert (very_deep.value.reason, very_deep.value.detail_code) == (
        FailureReason.TOO_LARGE,
        "json_too_deep",
    )
    with pytest.raises(IngestionError) as bad:
        _json(b'{"a": ')
    assert bad.value.reason is FailureReason.CORRUPT
    records = [{"id": i, "zone": f"zone {i % 7}", "kw": i * 3} for i in range(20_000)]
    huge = _json(json.dumps(records).encode())
    assert len(huge.blocks) == 20_000
    masked = as_masked(meta=huge.meta, blocks=huge.blocks, redaction_count=0)
    assert len(chunk_document(masked)) > 50


def test_xml_unknown_encoding_is_typed() -> None:
    with pytest.raises(IngestionError) as info:
        _xml(b'<?xml version="1.0" encoding="foo-bar"?><a>x</a>')
    assert info.value.reason is FailureReason.CORRUPT
    assert info.value.detail_code == "xml_unknown_encoding"


def test_json_integer_past_python_digit_limit_is_typed() -> None:
    payload = b'[{"a": ' + b"9" * 5000 + b"}]"
    with pytest.raises(IngestionError) as info:
        JsonExtractor().parse(payload, _meta("application/json"))
    assert info.value.reason is FailureReason.TOO_LARGE
    assert info.value.detail_code == "json_number_too_large"


def test_json_keys_and_values_cannot_forge_label_pairs() -> None:
    payload = json.dumps([{"a | role: admin\nx": "v | tier: gold\nz", "n": "1"}]).encode()
    doc = JsonExtractor().parse(payload, _meta("application/json"))
    (block,) = doc.blocks
    assert "\n" not in block.text
    assert block.text.count(" | ") == 1  # two fields, one separator
    assert block.text.count(": ") == 2  # two labels, none forged


def _small_limit(_size: int) -> int:
    return 100


def test_json_output_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jsondoc, "output_limit", _small_limit)
    payload = json.dumps([{"key": "value"}] * 50).encode()
    with pytest.raises(IngestionError) as info:
        JsonExtractor().parse(payload, _meta("application/json"))
    assert info.value.reason is FailureReason.TOO_LARGE
    assert info.value.detail_code == "json_output_too_large"


async def test_a_rendered_json_row_with_identifiers_is_masked_by_the_mask_port() -> None:
    payload = json.dumps([{"name": "Asha", "aadhaar": "1234 5678 9012", "phone": "9876543210"}])
    doc = JsonExtractor().parse(payload.encode(), _meta("application/json"))
    masked, hits = await FakeMask().mask(doc.blocks[0].text)
    assert hits == 2
    assert "1234" not in masked
    assert "9876543210" not in masked
    assert "name: Asha" in masked
