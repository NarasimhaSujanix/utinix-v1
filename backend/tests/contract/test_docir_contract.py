"""What Lens writes as DocIR is what `contracts/docir/docir.schema.json` describes.

The schema is the source of truth; the Python codec is checked against it in both directions:
everything Lens emits validates, and a value the schema refuses is refused by the codec too.
"""

# The parametrised mutations below edit an untyped JSON object on purpose: that is the input
# the codec must refuse. Typing each lambda would say nothing true about it.
# pyright: reportUnknownLambdaType=false, reportUnknownMemberType=false
# pyright: reportUnknownArgumentType=false

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, cast

import pytest
from jsonschema import Draft202012Validator

from utinix.lens.api import (
    DOCIR_VERSION,
    Block,
    BlockKind,
    DocBlock,
    DocIR,
    DocKind,
    DocPage,
    DocTable,
    DocumentMeta,
    ExtractorRun,
    OcrPage,
    OcrRegion,
    PageFacts,
    PageRoute,
    ParsedDocument,
    WireError,
    docir_blocks,
    docir_from_parsed,
    docir_from_wire,
    docir_to_wire,
)

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "contracts" / "docir" / "docir.schema.json"
SHA = "0123456789abcdef" * 4


def _validator() -> Draft202012Validator:
    schema = cast("dict[str, Any]", json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _ocr_document() -> DocIR:
    page = OcrPage(
        page=1,
        width=1000,
        height=1400,
        engine="paddleocr-vl-1.8",
        regions=(
            OcrRegion("header", "Tariff Order", (100, 20, 900, 60)),
            OcrRegion("paragraph_title", "3. Security deposit", (100, 100, 600, 140)),
            OcrRegion("text", "The deposit is refundable.", (100, 160, 900, 220)),
            OcrRegion(
                "table",
                "<table><tr><td>Slab</td><td>Rate</td></tr><tr><td>0-50</td><td>1.95</td></tr></table>",
                (100, 300, 900, 500),
            ),
        ),
    )
    return DocIR(
        doc_id="doc-1",
        sha256=SHA,
        mime="application/pdf",
        page_count=1,
        language_hints=("hi", "en"),
        extractor_runs=(ExtractorRun("paddleocr-vl-1.8", "1.8", PageRoute.OCR_VLM, (1,)),),
        pages=(DocPage(1, 1000, 1400, PageRoute.OCR_VLM, 0.9),),
        blocks=docir_blocks(page, PageRoute.OCR_VLM),
    )


def _native_document() -> DocIR:
    parsed = ParsedDocument(
        meta=DocumentMeta("", "text/plain"),
        blocks=(
            Block(BlockKind.HEADING, "1. Scope", None, ("1",)),
            Block(BlockKind.PARAGRAPH, "Applies to all consumers."),
            Block(BlockKind.TABLE, "Slab: 0-50 | Rate: 1.95"),
            Block(BlockKind.LIST_ITEM, "(a) domestic"),
            Block(BlockKind.CAPTION, "Figure 1"),
        ),
        pages=(PageFacts(1, 80, 0.0),),
    )
    return docir_from_parsed(parsed, doc_id="doc-2", sha256=SHA, extractor="text")


@pytest.mark.parametrize("build", [_ocr_document, _native_document])
def test_what_lens_emits_validates_against_the_contract(build: Any) -> None:
    wire = json.loads(json.dumps(docir_to_wire(build())))
    errors = sorted(_validator().iter_errors(wire), key=str)
    assert not errors, [error.message for error in errors]
    assert wire["v"] == DOCIR_VERSION


def test_the_contract_names_every_kind_and_route_lens_has() -> None:
    schema = cast("dict[str, Any]", json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    kinds = schema["$defs"]["block"]["properties"]["kind"]["enum"]
    routes = schema["$defs"]["route"]["enum"]
    assert sorted(kinds) == sorted(kind.value for kind in DocKind)
    assert sorted(routes) == sorted(route.value for route in PageRoute)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda w: w.update(v=2),
        lambda w: w.update(surprise=True),
        lambda w: w.pop("sha256"),
        lambda w: w.update(sha256="xyz"),
        lambda w: w["blocks"][0].update(kind="sidebar"),
        lambda w: w["blocks"][0].update(bbox=[0, 0, 2, 1]),
        lambda w: w["blocks"][0].update(page=0),
        lambda w: w["blocks"][0].pop("text"),
        lambda w: w["pages"][0].update(route="magic"),
        lambda w: w["pages"][0].update(quality_score=3),
        lambda w: w["extractor_runs"][0].update(pages=[1, 1]),
    ],
)
def test_the_schema_and_the_codec_refuse_the_same_things(mutate: Any) -> None:
    wire = copy.deepcopy(json.loads(json.dumps(docir_to_wire(_ocr_document()))))
    mutate(wire)
    assert list(_validator().iter_errors(wire)), "the schema accepted a value it must refuse"
    with pytest.raises(WireError):
        docir_from_wire(wire)


def test_a_table_block_keeps_its_cells_on_the_wire() -> None:
    document = _ocr_document()
    table = next(b for b in document.blocks if b.kind is DocKind.TABLE)
    assert isinstance(table, DocBlock)
    assert table.table == DocTable(rows=(("Slab", "Rate"), ("0-50", "1.95")), header_rows=1)
    assert docir_from_wire(json.loads(json.dumps(docir_to_wire(document)))) == document
