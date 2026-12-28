"""Input shapes for the real-Shield masking tests (I-6): record keys, tables, nesting.

Data only. The tests that use them are in ``tests/unit/test_api_lens_mask_blocks.py``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from tests.unit.lens.office_builder import minimal_docx

CON, SVC, IVRS, MOB, PAN = "12345678", "KA1234567", "N345678901", "9876543210", "ABCPD1234E"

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
