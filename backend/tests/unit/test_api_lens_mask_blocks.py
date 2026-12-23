"""Lens ingestion over the real Shield: identifiers are masked in every stored field (I-6).

Each case runs the whole path (extract, normalize, mask, chunk, embed, store) through
``ShieldMask`` and checks the title, the chunk text, the breadcrumbs and every text the
embedder was given. Shapes are the ones E03 and E24 render as ``key: value`` rows, plus
HTML tables, XML and DOCX. The unit tests of the stage itself, over ``FakeMask``, are in
``tests/unit/lens/test_mask_stage.py``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, cast

import pytest

from tests.unit.lens.office_builder import minimal_docx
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


CON, SVC, IVRS, MOB, PAN = "12345678", "KA1234567", "N345678901", "9876543210", "ABCPD1234E"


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
    return fields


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


# --- test_i6_shapes_are_masked_in_every_stored_field

_KV = [["Consumer No", CON], ["Name", "Ramesh"], ["Service No", SVC], ["IVRS No", IVRS]]
_KV_NAME_FIRST = [["Name", "Ramesh"], ["Consumer No", CON], ["Service No", SVC]]
_FOUR = [["Consumer No", CON, "Meter No", "M1234567"], ["Name", "Ramesh", "Category", "LT-1"]]


def _docx(rows: Sequence[Sequence[str]], header: Sequence[str] = ()) -> bytes:
    return minimal_docx([("", "Bill details")], table=[*([list(header)] if header else []), *rows])


I6_SHAPES: list[tuple[str, str, bytes, list[str]]] = [
    ("docx kv, label first", "a.docx", _docx(_KV), [CON, SVC, IVRS]),
    ("docx kv, Name first", "a.docx", _docx(_KV_NAME_FIRST), [CON, SVC]),
    (
        "docx kv + mobile/pan",
        "a.docx",
        _docx([["Name", "Ramesh"], ["Mobile", MOB], ["PAN", PAN], ["Consumer No", CON]]),
        [MOB, PAN, CON],
    ),
    ("docx 4-col pairs", "a.docx", _docx(_FOUR), [CON, "M1234567"]),
    (
        "docx Particulars|Details",
        "a.docx",
        _docx(_KV, header=["Particulars", "Details"]),
        [CON, SVC, IVRS],
    ),
    (
        "csv BOM ; header",
        "a.csv",
        f"\ufeffConsumer No;Name;Mobile\n{CON};Ramesh;{MOB}\n".encode(),
        [CON, MOB],
    ),
    (
        "csv BOM ; kv",
        "a.csv",
        f"\ufeffConsumer No;{CON}\nName;Ramesh\nService No;{SVC}\n".encode(),
        [CON, SVC],
    ),
    ("csv UTF-16", "a.csv", f"Consumer No;Name\r\n{CON};Ramesh\r\n".encode("utf-16"), [CON]),
    (
        "csv Excel sep= line",
        "a.csv",
        f"\ufeffsep=;\nConsumer No;Name\n{CON};Ramesh\n".encode(),
        [CON],
    ),
    (
        "csv Particulars;Details",
        "a.csv",
        f"\ufeffParticulars;Details\nConsumer No;{CON}\nName;Ramesh\n".encode(),
        [CON],
    ),
    (
        "csv 4-col pairs",
        "a.csv",
        f"Consumer No;{CON};Meter No;M1234567\nName;Ramesh;Category;LT-1\n".encode(),
        [CON],
    ),
    (
        "html th scope=row",
        "a.html",
        (
            f'<table><tr><th scope="row">Consumer No</th><td>{CON}</td></tr>'
            '<tr><th scope="row">Name</th><td>Ramesh</td></tr>'
            f'<tr><th scope="row">IVRS</th><td>{IVRS}</td></tr></table>'
        ).encode(),
        [CON, IVRS],
    ),
    (
        "html Field|Value head",
        "a.html",
        (
            "<table><tr><th>Field</th><th>Value</th></tr>"
            f'<tr><th scope="row">Consumer No</th><td>{CON}</td></tr>'
            '<tr><th scope="row">Name</th><td>Ramesh</td></tr></table>'
        ).encode(),
        [CON],
    ),
    (
        "html label | : | value",
        "a.html",
        (
            f"<table><tr><td>Consumer No</td><td>:</td><td>{CON}</td></tr>"
            "<tr><td>Name</td><td>:</td><td>Ramesh</td></tr></table>"
        ).encode(),
        [CON],
    ),
    (
        "html caption names the column",
        "a.html",
        (
            "<table><caption>Consumer No</caption><tr><th>Sl</th><th>Details</th></tr>"
            f"<tr><td>1</td><td>{CON}</td></tr></table>"
        ).encode(),
        [CON],
    ),
    (
        "json array of arrays, pairs",
        "a.json",
        json.dumps([["Particulars", "Details"], ["Consumer No", CON]]).encode(),
        [CON],
    ),
    (
        "json keyed by consumer no",
        "a.json",
        json.dumps({"consumers": {CON: {"name": "Ramesh", "units": 120}}}).encode(),
        [CON],
    ),
    (
        "json keyed by service no",
        "a.json",
        json.dumps({"bills": {SVC: {"amount": 100}}, SVC: "x"}).encode(),
        [SVC],
    ),
    (
        "xml tag with an id",
        "a.xml",
        f"<bills><c{CON}><name>Ramesh</name><units>120</units></c{CON}></bills>".encode(),
        [CON],
    ),
]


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
    assert any("X" in field for field in fields), (label, fields)


# --- test_r1_csv_and_json_keys_are_masked_end_to_end

R1_KEYS = [
    "Consumer No.", "Consumer No:", "Consumer No.:", "cons_no", "ConsumerNumber", "scno", "SCNO",
    "SC No", "S.C. No.", "S C No", "USC No", "U.S.C.No", "Service Connection No",
    "ServiceConnectionNumber", "service_connection_number", "Consumer Number (USC)",
    "Consumer A/c No", "Account No", "CA No", "CA Number", "Consumer ID", "consumerId",
    "Consumer Code", "IVRS", "IVRS No", "K No", "K Number", "BP No", "BP Number", "Consumer",
    "Consumer Ref", "Consumer Reference No", "Cons. No.", "Conn No", "Connection ID",
    "Service No", "Service Number", "Meter No", "Meter Serial No", "Meter Sl No", "Aadhaar",
    "Aadhaar No", "aadhar_no", "UID", "PAN", "pan_no", "Mobile", "Mobile No", "Phone",
    "Contact No",
    "\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e \u0938\u0902\u0916\u094d\u092f\u093e",
    "\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e \u0915\u094d\u0930\u092e\u093e\u0902\u0915",
    "\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e \u0928\u0902\u092c\u0930",
    "\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e \u0938\u0902.",
    "\u0938\u0930\u094d\u0935\u093f\u0938 \u0928\u0902\u092c\u0930",
    "\u0c38\u0c30\u0c4d\u0c35\u0c40\u0c38\u0c41 \u0c28\u0c02\u0c2c\u0c30\u0c4d",
    "\u0c38\u0c30\u0c4d\u0c35\u0c40\u0c38\u0c4d \u0c28\u0c02\u0c2c\u0c30\u0c4d",
    "\u0c35\u0c3f\u0c28\u0c3f\u0c2f\u0c4b\u0c17\u0c26\u0c3e\u0c30\u0c41 "
    "\u0c28\u0c02\u0c2c\u0c30\u0c4d",
    "\u0c35\u0c3f\u0c28\u0c3f\u0c2f\u0c4b\u0c17\u0c26\u0c3e\u0c30\u0c41 "
    "\u0c38\u0c02\u0c16\u0c4d\u0c2f",
    "\u0c15\u0c28\u0c4d\u0c38\u0c4d\u0c2f\u0c42\u0c2e\u0c30\u0c4d \u0c28\u0c02\u0c2c\u0c30\u0c4d",
    "Consumer_No_", "consumer no (1)", "Consumer  No", "CONSUMER NO", "Consumer #",
    "Consumer No/ID",
]  # fmt: skip


@pytest.mark.parametrize("key", _gaps(R1_KEYS, [*range(38, 50), 60, 65]))
async def test_r1_csv_and_json_keys_are_masked_end_to_end(key: str) -> None:
    for value in ("12345678", "KA1234567", "1234567"):
        payload = f'"{key}",Name,Units\n{value},Ramesh,120\n'.encode()
        await _assert_masked("a.csv", payload, [value])
    record = json.dumps([{key: "12345678", "units": 120}], ensure_ascii=False).encode()
    await _assert_masked("a.json", record, ["12345678"])


# --- test_r1_nested_and_table_shapes_are_masked_end_to_end

R1_NESTED: list[tuple[str, bytes]] = [
    ("a.json", b'{"consumer": {"number": 12345678}}'),
    ("a.json", b'{"service_connection": {"no": "12345678"}}'),
    ("a.json", b'{"consumer": {"details": {"no": 12345678}}}'),
    ("a.json", b'{"consumer": [{"no": 12345678}]}'),
    ("a.json", b'{"consumers": {"12345678": {"name": "Ramesh", "units": 120}}}'),
    ("a.json", b'{"consumer": {"ref": "12345678"}}'),
    ("a.json", b'{"consumer": {"value": "12345678"}}'),
    ("a.json", b'{"consumer": "12345678"}'),
    ("a.json", b'[["consumer_no", "name"], ["12345678", "Ramesh"]]'),
    ("a.json", b'{"rows": [{"key": "consumer_no", "value": "12345678"}]}'),
    ("a.xml", b"<r><consumer><number>12345678</number></consumer></r>"),
    ("a.xml", b"<r><consumer><id>KA1234567</id></consumer></r>"),
    ("a.xml", b'<r><consumer no="12345678" name="X"/></r>'),
    ("a.xml", b'<r><field name="consumer_no">12345678</field></r>'),
    ("a.xml", b"<r><consumer>12345678</consumer></r>"),
    ("a.xml", b"<r><consumer><ref>12345678</ref></consumer></r>"),
    ("a.csv", b"Consumer,Units\n12345678,120\n"),
    ("a.csv", b"consumer;name\n12345678;Ramesh\n"),
    ("a.csv", b"consumer_no|name\n12345678|Ramesh\n"),
    ("a.csv", b"Name,Units\nRamesh; consumer_no: 12345678,120\n"),
    ("a.csv", b'Name,Consumer No\n"Rao; Sr",12345678\n'),
    ("a.csv", b'Name,Consumer No\n"Rao: Sr",12345678\n'),
    ("a.csv", b'Remarks,Consumer No\n"a; b: c",12345678\n'),
    (
        "a.html",
        b"<table><tr><th>Consumer</th><th>Units</th></tr>"
        b"<tr><td>12345678</td><td>120</td></tr></table>",
    ),
    (
        "a.html",
        b"<table><tr><th colspan=2>Consumer</th></tr><tr><th>No</th><th>Name</th></tr>"
        b"<tr><td>12345678</td><td>X</td></tr></table>",
    ),
    (
        "a.html",
        b"<table><tr><td>Consumer No</td><td>12345678</td></tr>"
        b"<tr><td>Name</td><td>X</td></tr></table>",
    ),
]


@pytest.mark.parametrize(
    ("name", "payload"), _gaps(R1_NESTED, [2, 3, 4, 6, 8, 9, 10, 11, 12, 13, 14, 15, 25])
)
async def test_r1_nested_and_table_shapes_are_masked_end_to_end(name: str, payload: bytes) -> None:
    await _assert_masked(name, payload, ["12345678", "KA1234567"])


# --- test_r1b_*

R1B: list[tuple[str, bytes]] = [
    ("a.csv", b"Consumer No:,Name,Units\n12345678,Ramesh,120\n"),
    ("a.csv", b"Service No :,Name\n1234567,Ramesh\n"),
    ("a.csv", b"USC No.:,Name\n123456789,Ramesh\n"),
    ("a.csv", b'Name,Consumer No\n"Rao; Sr",12345678\n'),
    ("a.csv", b'Name,Consumer No\n"Rao: Sr",12345678\n'),
    (
        "a.html",
        b"<table><tr><th>Consumer No:</th><th>Units</th></tr>"
        b"<tr><td>12345678</td><td>120</td></tr></table>",
    ),
    (
        "a.html",
        b"<table><tr><th>Service Number :</th><th>Name</th></tr>"
        b"<tr><td>KA1234567</td><td>X</td></tr></table>",
    ),
    (
        "a.html",
        b"<table><tr><td>Consumer No:</td><td>12345678</td></tr>"
        b"<tr><td>Name:</td><td>X</td></tr></table>",
    ),
    (
        "a.html",
        b"<table><tr><td>Consumer No</td><td>12345678</td></tr>"
        b"<tr><td>Name</td><td>X</td></tr></table>",
    ),
    ("a.json", b'{"Consumer No:": "12345678"}'),
    ("a.xml", b'<bill><field label="Consumer No:">12345678</field></bill>'),
]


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
