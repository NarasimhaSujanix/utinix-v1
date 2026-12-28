"""`CortexOcr`: Cortex's OCR readers as Lens's `OcrPort`, and the Chat lane built on Shield."""

from __future__ import annotations

import pytest

from utinix.api.lens_adapters import CortexOcr, build_attachment_deps
from utinix.cortex.errors import (
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
)
from utinix.cortex.fakes import FakeEmbedder, FakeOcrReader
from utinix.lens.api import (
    OcrReplyError,
    OcrUnavailable,
    PageImage,
    PageRoute,
    default_registry,
    read_attachment,
)

LITE, VLM = PageRoute.OCR_LITE, PageRoute.OCR_VLM
PAGE = PageImage(page=7, data=b"picture", width=800, height=600)
LINES = {
    "width": 800,
    "height": 600,
    "rec_texts": ["Tariff order"],
    "rec_scores": [0.98],
    "rec_boxes": [[10, 10, 200, 40]],
    "rec_polys": [[[10, 10], [200, 10], [200, 40], [10, 40]]],
}
LAYOUT = {
    "width": 800,
    "height": 600,
    "parsing_res_list": [
        {"block_label": "text", "block_content": "Tariff order", "block_bbox": [10, 10, 200, 40]}
    ],
}


@pytest.mark.parametrize(("route", "name"), [(LITE, "ocr_lite"), (VLM, "ocr")])
async def test_each_route_asks_its_reader(route: PageRoute, name: str) -> None:
    reader = FakeOcrReader({"ocr_lite": LINES, "ocr": LAYOUT})
    page = await CortexOcr(reader).read_page(PAGE, route=route, language_hints=("hi",))
    assert reader.calls == [(name, "image/png", len(PAGE.data))]
    assert (page.page, page.width, page.height) == (7, 800, 600)
    assert [region.content for region in page.regions] == ["Tariff order"]


@pytest.mark.parametrize("error", [ModelUnavailable, ModelTimeout, ModelOverloaded])
async def test_an_outage_is_one_the_pipeline_retries(error: type[Exception]) -> None:
    port = CortexOcr(FakeOcrReader({"ocr": error("down")}))
    with pytest.raises(OcrUnavailable):
        await port.read_page(PAGE, route=VLM, language_hints=())


@pytest.mark.parametrize("reply", [InvalidModelOutput("no"), None, [], {"rec_texts": "x"}])
async def test_a_page_the_reader_failed_on_is_that_route_failing(reply: object) -> None:
    port = CortexOcr(FakeOcrReader({"ocr_lite": reply}))
    with pytest.raises(OcrReplyError):
        await port.read_page(PAGE, route=LITE, language_hints=())


async def test_a_route_that_is_not_deployed_is_never_asked() -> None:
    reader = FakeOcrReader({"ocr_lite": LINES})
    port = CortexOcr(reader, routes=frozenset({LITE}))
    with pytest.raises(OcrUnavailable):
        await port.read_page(PAGE, route=VLM, language_hints=())
    assert reader.calls == []


async def test_an_attachment_is_masked_by_shield_and_embedded_by_cortex() -> None:
    deps = build_attachment_deps(embedder=FakeEmbedder(), registry=default_registry())
    payload = b"The deposit for Aadhaar 2234 5678 9012 is refundable when the connection is closed."
    read = await read_attachment(deps, payload, filename="note.txt")
    assert "refundable" in read.chunks[0].text
    assert "5678" not in read.chunks[0].text
    assert read.chunks[0].embedding.dense
