"""The optional `pictures` key of the parser wire format: round trip, and a child that lies."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from utinix.lens.api import Block, BlockKind, DocumentMeta, ParsedDocument, PictureRef
from utinix.lens.internal.model import Box
from utinix.lens.internal.wire import (
    MAX_WIRE_PICTURES,
    WireError,
    document_from_wire,
    document_to_wire,
)

_SEED = DocumentMeta(title="Seed Title", media_type="application/x-test")
_BLOCKS = tuple(Block(BlockKind.PARAGRAPH, f"block {n}", page=1) for n in range(3))


def _document(*pictures: PictureRef) -> ParsedDocument:
    return ParsedDocument(meta=replace(_SEED, page_count=2), blocks=_BLOCKS, pictures=pictures)


def _row(**changes: object) -> dict[str, object]:
    row: dict[str, object] = {
        "media": 1,
        "after": 1,
        "page": 1,
        "width": 40,
        "height": 30,
        "size_bytes": 75,
        "format": "png",
        "box": [1, 0.1, 0.2, 0.5, 0.6],
        "extent": [914400, 457200],
        "uses": 1,
    }
    return {**row, **changes}


def _wire(*rows: object) -> dict[str, Any]:
    wire: dict[str, Any] = json.loads(json.dumps(document_to_wire(_document())))
    wire["pictures"] = list(rows)
    return wire


def test_pictures_round_trip() -> None:
    document = _document(
        PictureRef(3, 0, 1, 40, 30, 75, "png", Box(1, 0.1, 0.2667, 0.5, 0.6667), (914400, 457200)),
        PictureRef(1, 2, 2, 1600, 1200, 2**40, "jpeg", None, (5, 7), uses=12),
        PictureRef(2, 3, None, 0, 0, 0, "other"),
    )
    wire = json.loads(json.dumps(document_to_wire(document)))
    assert document_from_wire(wire, _SEED) == document


def test_a_document_without_pictures_carries_no_key() -> None:
    wire = document_to_wire(_document())
    assert "pictures" not in wire
    assert document_from_wire(json.loads(json.dumps(wire)), _SEED).pictures == ()
    assert document_from_wire(_wire(), _SEED).pictures == ()  # an empty list is no pictures


def test_a_valid_row_is_read() -> None:
    (picture,) = document_from_wire(_wire(_row()), _SEED).pictures
    assert picture == PictureRef(
        1, 1, 1, 40, 30, 75, "png", Box(1, 0.1, 0.2, 0.5, 0.6), (914400, 457200)
    )
    assert document_from_wire(_wire(_row(after=3)), _SEED).pictures[0].after == 3  # after the last


@pytest.mark.parametrize(
    "rows",
    [
        [{k: v for k, v in _row().items() if k != "uses"}],
        [_row(name="image1.png")],  # no key outside the closed set, least of all a string
        [[1, 1, 1, 40, 30, 75, "png", None, None, 1]],
        [None],
        [_row(media=0)],
        [_row(media=True)],
        [_row(media="1")],
        [_row(media=2**31)],
        [_row(after=-1)],
        [_row(after=4)],  # past the last block
        [_row(after=1.0)],
        [_row(page=0)],
        [_row(page=3)],  # past the last page
        [_row(page="1")],
        [_row(width=-1)],
        [_row(width=0)],  # known in one direction only
        [_row(width=2**31)],
        [_row(height=10**400)],
        [_row(size_bytes=-1)],
        [_row(size_bytes=2**64)],
        [_row(format="gif")],
        [_row(format=1)],
        [_row(format=["png"])],
        [_row(format=None)],
        [_row(box=[2, 0.1, 0.2, 0.5, 0.6])],  # on another page than the picture
        [_row(box=[1, 0.5, 0.2, 0.1, 0.6])],
        [_row(box=[1, 0.1, 0.2, 0.5, 1.5])],
        [_row(box=[1, 0.1, 0.2, 0.5])],
        [_row(box=[1, 0.1, 0.2, 0.5, float("nan")])],
        [_row(box="none")],
        [_row(page=None)],  # a box needs a page
        [_row(extent=[914400])],
        [_row(extent=[914400, 0])],
        [_row(extent=[914400, 1.5])],
        [_row(extent=[914400, 2**63])],
        [_row(extent={"cx": 1, "cy": 1})],
        [_row(uses=0)],
        [_row(uses=True)],
        [_row(media=1), _row(media=1)],  # one reference per media part
        [_row(media=1, after=2), _row(media=2, after=1)],  # not in reading order
    ],
)
def test_a_bad_row_refuses_the_reply(rows: list[object]) -> None:
    with pytest.raises(WireError):
        document_from_wire(_wire(*rows), _SEED)


@pytest.mark.parametrize("pictures", [{}, "x", 5, None, [[]], {"0": _row()}])
def test_pictures_must_be_a_list_of_rows(pictures: object) -> None:
    wire = _wire()
    wire["pictures"] = pictures
    with pytest.raises(WireError):
        document_from_wire(wire, _SEED)


def test_at_most_five_thousand_pictures() -> None:
    assert MAX_WIRE_PICTURES == 5_000
    rows = [_row(media=n, box=None) for n in range(1, MAX_WIRE_PICTURES + 2)]
    assert len(document_from_wire(_wire(*rows[:-1]), _SEED).pictures) == MAX_WIRE_PICTURES
    with pytest.raises(WireError):
        document_from_wire(_wire(*rows), _SEED)


def test_a_refusal_quotes_nothing_from_the_row() -> None:
    with pytest.raises(WireError) as caught:
        document_from_wire(_wire(_row(format="SECRETMARKER")), _SEED)
    assert "SECRETMARKER" not in str(caught.value)
