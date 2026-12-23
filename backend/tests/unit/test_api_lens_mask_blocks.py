"""Lens ingestion over the real Shield: identifiers are masked in every stored field (I-6).

Each case runs the whole path (extract, normalize, mask, chunk, embed, store) through
``ShieldMask`` and checks the title, the chunk text, the breadcrumbs and every text the
embedder was given. Shapes are the ones E03 and E24 render as ``key: value`` rows, plus
HTML tables, XML and DOCX. The unit tests of the stage itself, over ``FakeMask``, are in
``tests/unit/lens/test_mask_stage.py``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any, cast

import pytest

from tests.unit.lens.mask_shapes import (
    CON,
    I6_SHAPES,
    MOB,
    PAN,
    R1_KEYS,
    R1_NESTED,
    R1B,
    SVC,
)
from utinix.api.lens_adapters import ShieldMask
from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    IngestionDeps,
    JobState,
    MaskBlock,
    ParsedDocument,
    default_registry,
    ingest_object,
)
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeObjectStore,
)
from utinix.lens.internal.pipeline import _mask_document  # pyright: ignore[reportPrivateUsage] - the stage under test
from utinix.lens.ports import Embedding, IngestionJob

# Cases whose keyed record values leak today: Shield masks labels written inline in the text
# but not the value of a record key (a column header, a JSON key, an XML tag or a table label).
# Handed off to the Shield owner as S4. The marks are strict, so they must go when S4 lands.
_S4_GAP = pytest.mark.xfail(
    strict=True,
    reason="I-6 gap: keyed record values need Shield record-key masking (S4), handed off to "
    "Shield; remove this mark when it lands",
)


@pytest.fixture(autouse=True)
def _no_token_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests cover masking, not the token floor, which refuses their one-line payloads."""
    monkeypatch.setattr("utinix.lens.internal.quality.MIN_TOKENS_PER_PAGE", 0)


def _gaps(
    rows: Sequence[object], leaking: Sequence[int], *, ids: Sequence[str] = ()
) -> list[object]:
    """``rows`` as pytest params, with the ones at the ``leaking`` positions marked as the gap."""
    params: list[object] = []
    for position, row in enumerate(rows):
        values: tuple[Any, ...] = (
            tuple(cast("tuple[Any, ...]", row)) if isinstance(row, tuple) else (row,)
        )
        params.append(
            pytest.param(
                *values,
                marks=_S4_GAP if position in leaking else (),
                id=ids[position] if ids else None,
            )
        )
    return params


class _RecordingEmbedder:
    def __init__(self) -> None:
        self.inputs: list[str] = []
        self._inner = FakeEmbedder()

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        self.inputs.extend(texts)
        return await self._inner.embed(texts)


async def _stored_fields(filename: str, payload: bytes) -> list[str]:
    """Every text that reached the store or the embedder for one ingested file."""
    embedder = _RecordingEmbedder()
    chunks = FakeChunkStore()
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": payload}),
        mask=ShieldMask(),
        embedder=embedder,
        chunks=chunks,
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
    )
    job = IngestionJob(
        job_id="j1", collection_id="c1", object_ref="o1", doc_family_id="f1", filename=filename
    )
    result = await ingest_object(deps, job)
    assert result.state is JobState.SUCCEEDED, result
    write = chunks.writes[0]
    fields = [write.meta.title, *embedder.inputs]
    for chunk in write.chunks:
        fields += [chunk.text, " > ".join(chunk.breadcrumb)]
    return fields


async def _assert_masked(filename: str, payload: bytes, secrets: Sequence[str]) -> list[str]:
    fields = await _stored_fields(filename, payload)
    for secret in secrets:
        assert not any(secret in field for field in fields), (filename, secret, fields)
        for head in _digit_heads(secret):
            assert not any(head in field for field in fields), (filename, head, fields)
    return fields


def _digit_heads(secret: str) -> list[str]:
    """Runs of four or more digits of ``secret`` apart from the last four, which Shield keeps."""
    runs = re.findall(r"\d+", secret)
    if runs:
        runs[-1] = runs[-1][:-4]
    return [run for run in runs if len(run) >= 4]


# --- test_identifiers_masked_everywhere


async def test_identifiers_masked_everywhere() -> None:
    md = (
        f"# Consumer {PAN}\n\nAadhaar 2345 6789 0124 and mobile +91 98765 43210.\n\n"
        "Consumer number 12-3456789012 and service no 112233445566.\n\n"
        "| Name | Phone |\n|---|---|\n| Ravi | 9876543210 |\n"
    )
    secrets = (PAN, "2345 6789 0124", "98765 43210", "3456789012", "112233445566", MOB)
    fields = await _assert_masked("pii.md", md.encode(), secrets)
    assert fields[0].startswith("Consumer ")
    assert "XXXX" in fields[0]
    # The table-row phone is present as a mask that keeps its last four digits, not dropped.
    assert any("XXXX" in f and "3210" in f and MOB not in f for f in fields[2:])


# --- test_i6_shapes_are_masked_in_every_stored_field


@pytest.mark.parametrize(
    ("label", "name", "payload", "ids"),
    _gaps(
        I6_SHAPES,
        [0, 1, 2, 3, 4, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18],
        ids=[shape[0] for shape in I6_SHAPES],
    ),
)
async def test_i6_shapes_are_masked_in_every_stored_field(
    label: str, name: str, payload: bytes, ids: list[str]
) -> None:
    fields = await _assert_masked(name, payload, ids)
    assert any("XXXX" in field for field in fields), (label, fields)


# --- test_r1_csv_and_json_keys_are_masked_end_to_end


@pytest.mark.parametrize("key", _gaps(R1_KEYS, [*range(38, 50), 60, 65]))
async def test_r1_csv_and_json_keys_are_masked_end_to_end(key: str) -> None:
    for value in ("12345678", "KA1234567", "1234567"):
        payload = f'"{key}",Name,Units\n{value},Ramesh,120\n'.encode()
        await _assert_masked("a.csv", payload, [value])
    record = json.dumps([{key: "12345678", "units": 120}], ensure_ascii=False).encode()
    await _assert_masked("a.json", record, ["12345678"])


# --- test_r1_nested_and_table_shapes_are_masked_end_to_end


@pytest.mark.parametrize(
    ("name", "payload"), _gaps(R1_NESTED, [2, 3, 4, 6, 8, 9, 10, 11, 12, 13, 14, 15, 25])
)
async def test_r1_nested_and_table_shapes_are_masked_end_to_end(name: str, payload: bytes) -> None:
    await _assert_masked(name, payload, ["12345678", "KA1234567"])


# --- test_r1b_*


@pytest.mark.parametrize(("name", "payload"), _gaps(R1B, [5, 6, 7, 8, 9, 10]))
async def test_r1b_keys_ending_in_a_colon_are_masked_and_never_doubled(
    name: str, payload: bytes
) -> None:
    fields = await _assert_masked(name, payload, ["12345678", "1234567", "KA1234567", "123456789"])
    assert not any("::" in field for field in fields), fields


@pytest.mark.parametrize(
    "text",
    [
        "Consumer No:: 12345678",
        "Consumer No.:- 12345678",
        "Consumer No : 12345678",
        "Consumer No.:12345678",
    ],
)
async def test_r1b_text_path_colon_variants_are_masked(text: str) -> None:
    await _assert_masked("a.txt", f"{text}\n".encode(), ["12345678"])


# --- test_identifier_keys_are_masked_at_parse_time (now: at mask time, in the breadcrumb)


@_S4_GAP
async def test_identifier_keys_are_masked_at_parse_time() -> None:
    """Records keyed by an identifier have it in the breadcrumb or the row; neither is stored."""
    xml = f"<bills><c{CON}><name>Ramesh</name></c{CON}></bills>".encode()
    await _assert_masked("a.xml", xml, [CON])
    data = json.dumps({"consumers": {CON: {"name": "Ramesh"}}, SVC: "x"}).encode()
    await _assert_masked("a.json", data, [CON, SVC])


# --- the adapter itself


async def test_the_adapter_keeps_blocks_order_and_breadcrumb_depth() -> None:
    blocks = [
        MaskBlock("Aadhaar 2345 6789", ("Holder",)),
        MaskBlock("0124 is on file", ("Holder", "Notes")),
        MaskBlock("A plain sentence.", ()),
    ]
    masked, hits = await ShieldMask().mask_blocks(blocks)
    assert hits >= 1
    assert [len(m.path) for m in masked] == [1, 2, 0]
    assert masked[2].text == "A plain sentence."
    assert "6789" not in masked[0].text
    assert "0124" not in masked[1].text


async def test_the_store_time_net_masks_breadcrumbs_over_shield() -> None:
    document = ParsedDocument(
        meta=DocumentMeta(title="t", media_type="text/plain"),
        blocks=(
            Block(
                kind=BlockKind.PARAGRAPH,
                text="Units consumed 120 in April. " * 4,
                path=("consumers", SVC),
            ),
        ),
    )
    masked = await _mask_document(ShieldMask(), document)
    assert masked.blocks[0].path[0] == "consumers"
    assert SVC not in masked.blocks[0].path[1]


async def test_a_title_split_with_the_next_block_is_masked_over_shield() -> None:
    fields = await _stored_fields("a.md", b"# Consumer 1234 5678 9012\n\n9012 is on file.")
    assert not any("1234" in field or "5678" in field for field in fields), fields
    heading = (
        await _mask_document(
            ShieldMask(),
            ParsedDocument(
                meta=DocumentMeta(title="Consumer 1234 5678", media_type="text/plain"),
                blocks=(Block(kind=BlockKind.PARAGRAPH, text="9012 is on file."),),
            ),
        )
    ).meta.title
    assert "1234" not in heading
    assert "5678" not in heading
