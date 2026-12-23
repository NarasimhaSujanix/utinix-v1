"""JSON extraction for chat-attached documents (ADR 0023).

Covers: leaves become ``path: value`` blocks with a root-to-leaf breadcrumb, scalars render
the way JSON names them (``null``, ``true``, numbers via ``repr``), a deep structure is
``TOO_LARGE`` not ``RecursionError``, a non-UTF-8 payload is ``UNDECODABLE``, invalid JSON
is ``CORRUPT``, and an empty payload-of-leaves is ``EMPTY_DOCUMENT``.
"""

from __future__ import annotations

import json

import pytest

from utinix.lens.internal.extractors.jsondoc import MAX_JSON_DEPTH, JsonExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta


def _meta() -> DocumentMeta:
    return DocumentMeta(title="inventory.json", media_type="application/json")


def test_each_leaf_becomes_a_block_keyed_by_its_path() -> None:
    doc = JsonExtractor().parse(
        b'{"users": [{"name": "alice", "age": 30}, {"name": "bob"}]}',
        _meta(),
    )
    texts = [b.text for b in doc.blocks]
    assert "users.0.name: alice" in texts
    assert "users.0.age: 30" in texts
    assert "users.1.name: bob" in texts
    assert all(b.kind is BlockKind.PARAGRAPH for b in doc.blocks)


def test_scalars_render_in_their_json_form() -> None:
    doc = JsonExtractor().parse(b'{"ok": true, "note": null, "count": 0}', _meta())
    assert {b.text for b in doc.blocks} == {"ok: true", "note: null", "count: 0"}


def test_a_top_level_scalar_is_keyed_as_value() -> None:
    doc = JsonExtractor().parse(b'"hello"', _meta())
    assert doc.blocks[0].text == "value: hello"


def test_a_deep_structure_quarantines_as_too_large() -> None:
    # Build a nested object past the depth cap.
    data: object = "leaf"
    for _ in range(MAX_JSON_DEPTH + 5):
        data = {"n": data}
    with pytest.raises(IngestionError) as info:
        JsonExtractor().parse(json.dumps(data).encode(), _meta())
    assert info.value.reason is FailureReason.TOO_LARGE
    assert info.value.detail_code == "json_too_deep"


def test_non_utf8_is_undecodable() -> None:
    with pytest.raises(IngestionError) as info:
        JsonExtractor().parse(b"\xff\xfe\x00bad", _meta())
    assert info.value.reason is FailureReason.UNDECODABLE


def test_invalid_json_is_corrupt() -> None:
    with pytest.raises(IngestionError) as info:
        JsonExtractor().parse(b"{not valid}", _meta())
    assert info.value.reason is FailureReason.CORRUPT


def test_an_empty_object_is_empty_document() -> None:
    with pytest.raises(IngestionError) as info:
        JsonExtractor().parse(b"{}", _meta())
    assert info.value.reason is FailureReason.EMPTY_DOCUMENT


def test_path_breadcrumb_is_carried_on_the_block() -> None:
    doc = JsonExtractor().parse(b'{"a": {"b": "c"}}', _meta())
    assert doc.blocks[0].path == ("a", "b")


def test_media_types_claims_only_application_json() -> None:
    assert JsonExtractor().media_types == frozenset({"application/json"})
