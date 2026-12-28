"""The parser wire codec: JSON in, the parent's own schema out, never trusting the child."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from datetime import date

import pytest

from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    FailureReason,
    IngestionError,
    PageFacts,
    ParsedDocument,
)
from utinix.lens.internal.wire import (
    WireError,
    document_from_wire,
    document_to_wire,
    failure_from_wire,
    failure_to_wire,
)

_SEED = DocumentMeta(
    title="Seed Title",
    media_type="application/pdf",
    effective_from=date(2026, 4, 1),
)


_PAGE: dict[str, object] = {
    "page": 1,
    "text_chars": 1,
    "image_coverage": 0.0,
    "path_segments": 0,
    "legacy_font": False,
}


def _valid() -> dict[str, object]:
    return {
        "v": 1,
        "page_count": 2,
        "blocks": [{"kind": "paragraph", "text": "hello", "page": 1, "path": ["A"]}],
        "pages": [
            {
                "page": 1,
                "text_chars": 5,
                "image_coverage": 0.0,
                "path_segments": 0,
                "legacy_font": False,
            }
        ],
    }


def test_document_round_trips() -> None:
    blocks = (
        *(
            Block(kind, f"text {kind.value}", page=index + 1, path=("Top", str(index)))
            for index, kind in enumerate(BlockKind)
        ),
        Block(BlockKind.PARAGRAPH, "no page"),
    )
    document = ParsedDocument(
        meta=replace(_SEED, page_count=7),
        blocks=blocks,
        pages=(PageFacts(1, 10, 0.25), PageFacts(2, 0, 1.0, 1200, True)),
    )
    wire = json.loads(json.dumps(document_to_wire(document)))
    assert document_from_wire(wire, _SEED) == document


def test_child_title_is_ignored() -> None:
    wire = _valid()
    assert "title" not in wire
    parsed = document_from_wire(wire, _SEED)
    assert parsed.meta == replace(_SEED, page_count=2)
    assert parsed.meta.title == "Seed Title"


def _with(**changes: object) -> dict[str, object]:
    return {**_valid(), **changes}


def _block(**changes: object) -> dict[str, object]:
    block: dict[str, object] = {"kind": "paragraph", "text": "t", "page": 1, "path": []}
    return _with(blocks=[{**block, **changes}])


@pytest.mark.parametrize(
    "bad",
    [
        _with(surprise=1),
        _block(kind="script"),
        _block(page=0),
        _block(text=5),
        _block(path=[1]),
        _block(extra="x"),
        _with(pages=[{**_PAGE, "legacy_font": 1}]),
        _with(pages=[{**_PAGE, "legacy_font": "yes"}]),
        _with(pages=[{**_PAGE, "path_segments": -1}]),
        _with(pages=[{**_PAGE, "path_segments": 10**400}]),
        _with(pages=[{**_PAGE, "path_segments": True}]),
        _with(pages=[{**_PAGE, "path_segments": 1.5}]),
        _with(pages=[{k: v for k, v in _PAGE.items() if k != "legacy_font"}]),
        _with(pages=[{k: v for k, v in _PAGE.items() if k != "path_segments"}]),
        _with(
            pages=[
                {
                    "page": 1,
                    "text_chars": 1,
                    "image_coverage": math.nan,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(
            pages=[
                {
                    "page": 1,
                    "text_chars": 1,
                    "image_coverage": math.inf,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(
            pages=[
                {
                    "page": 0,
                    "text_chars": 1,
                    "image_coverage": 0.0,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(
            pages=[
                {
                    "page": 1,
                    "text_chars": True,
                    "image_coverage": 0.0,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(v=2),
        _with(page_count="2"),
        _with(page_count=True),
        _with(blocks="x"),
        "not a dict",
        _with(
            pages=[
                {
                    "page": 1,
                    "text_chars": 1,
                    "image_coverage": 10**400,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(
            pages=[
                {
                    "page": 1,
                    "text_chars": 1,
                    "image_coverage": 2,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(
            pages=[
                {
                    "page": 1,
                    "text_chars": 1,
                    "image_coverage": -1,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(
            pages=[
                {
                    "page": 10**400,
                    "text_chars": 1,
                    "image_coverage": 0.0,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(
            pages=[
                {
                    "page": 1,
                    "text_chars": 10**400,
                    "image_coverage": 0.0,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(page_count=10**400),
        _with(page_count=2**31),
        _block(page=10**400),
        _block(page=3),
        _with(
            pages=[
                {
                    "page": 3,
                    "text_chars": 1,
                    "image_coverage": 0.0,
                    "path_segments": 0,
                    "legacy_font": False,
                }
            ]
        ),
        _with(v=True),
        _with(v=1.0),
    ],
)
def test_bad_document_is_wire_error(bad: object) -> None:
    with pytest.raises(WireError):
        document_from_wire(bad, _SEED)


def test_failure_round_trips() -> None:
    error = IngestionError(FailureReason.ENCRYPTED, "pdf_encrypted")
    rebuilt = failure_from_wire(json.loads(json.dumps(failure_to_wire(error))))
    assert rebuilt.reason is FailureReason.ENCRYPTED
    assert rebuilt.detail_code == "pdf_encrypted"


def test_failure_detail_with_text_is_refused() -> None:
    wire = {"reason": "corrupt", "detail_code": "Ramesh Kumar"}
    with pytest.raises(WireError) as caught:
        failure_from_wire(wire)
    assert "Ramesh" not in str(caught.value)


def test_child_cannot_claim_an_outage() -> None:
    with pytest.raises(WireError):
        failure_from_wire({"reason": "dependency_unavailable", "detail_code": "x"})


@pytest.mark.parametrize(
    "bad",
    [
        {"reason": "nope", "detail_code": ""},
        {"reason": "corrupt"},
        {"reason": "corrupt", "detail_code": "", "x": 1},
        {"reason": "corrupt", "detail_code": 3},
        {"reason": "corrupt", "detail_code": "a" * 65},
        {"reason": 5, "detail_code": ""},
        {"reason": ["corrupt"], "detail_code": ""},
        {"reason": {"a": 1}, "detail_code": ""},
        [],
    ],
)
def test_bad_failure_is_wire_error(bad: object) -> None:
    with pytest.raises(WireError):
        failure_from_wire(bad)


_HOSTILE: list[object] = [
    None,
    True,
    1,
    1.5,
    "x",
    [],
    [[[[]]]],
    {},
    {"v": 1},
    10**400,
    -(10**400),
    float("inf"),
    {"v": 1, "page_count": [], "blocks": [], "pages": []},
    {"v": 1, "page_count": None, "blocks": [[]], "pages": [{}]},
    {
        "v": 1,
        "page_count": None,
        "blocks": [{"kind": {}, "text": [], "page": "1", "path": 0}],
        "pages": [],
    },
    {"v": 1, "page_count": None, "blocks": [], "pages": [], "extra": {"a": [1, 2]}},
    {1: "non-str key"},
]


@pytest.mark.parametrize("hostile", _HOSTILE)
def test_decoders_raise_only_wire_error(hostile: object) -> None:
    with pytest.raises(WireError):
        document_from_wire(hostile, _SEED)
    with pytest.raises(WireError):
        failure_from_wire(hostile)
