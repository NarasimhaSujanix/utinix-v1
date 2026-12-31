"""PDFs from the Adobe Scan app: the page notes it embeds are let through, and nothing else is.

The app embeds one small JSON file a page, `pageEntities.json`. It has no use here and is never
opened, but it is an embedded file, so every scan made on a phone was refused (198 of 3,143 real
tender PDFs). Each test below is one way to pass something else off as such a note.
"""

from __future__ import annotations

import contextlib
import json
import time
import zlib

import pytest

from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.lens.internal.detect import PDF_MEDIA_TYPE
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.intake import EXTENSIONS, IntakePolicy, admit

POLICY = IntakePolicy(allowed_media_types=frozenset(EXTENSIONS), max_bytes=8 << 20, max_pages=50)
PDF = minimal_pdf(["The licensee shall maintain supply."])
NOTE = b'{ "type": "Form", "isBackSide": false }'
LONG_NOTE = b'{"type":"Document","isBackSide":false,"languages":["en-us"],"usedOnDeviceOCR":false}'
EMBEDDED = (FailureReason.MACROS_PRESENT, "pdf_embedded_file")

SPEC = (
    b"\n6 0 obj\r\n<</AFRelationship/ADBE_Contact_Private/EF<</F 7 0 R>>/F(pageEntities.json)"
    b"/Type/Filespec/UF(pageEntities.json)>>\r\nendobj\r\n"
)
TYPE = b"/Subtype/application#2Fjson/Type/EmbeddedFile"


def _note(
    data: bytes = NOTE, *, keys: bytes = TYPE, length: int | None = None, number: int = 7
) -> bytes:
    size = len(data) if length is None else length
    return (
        b"%d 0 obj\r\n<</DL %d/Length %d/Params<</ModDate(D:20250409164111+05'30')/Size %d>>%s>>"
        b"stream\r\n%s\r\nendstream\r\nendobj\r\n" % (number, size, size, size, keys, data)
    )


def _pdf(body: bytes) -> bytes:
    return PDF.replace(b"%%EOF", body + b"\n%%EOF")


def _refusal(payload: bytes, policy: IntakePolicy = POLICY) -> tuple[FailureReason, str]:
    with pytest.raises(IngestionError) as info:
        admit(payload, "a.pdf", policy)
    return info.value.reason, info.value.detail_code


# The ways the notes are written in the real files, by the app and by tools that saved them again.
SPACED = (
    b"\n6 0 obj\n<<\n/AFRelationship /ADBE_Contact_Private\n/EF <<\n/F 7 0 R\n>>\n"
    b"/F (pageEntities\\056json)\n/Type /Filespec\n/UF (pageEntities\\056json)\n>>\nendobj\n"
    b"7 0 obj\n<<\n/DL 39\n/Params <<\n/ModDate (D\\07220250409164111)\n/Size 39\n>>\n"
    b"/Subtype /application#2Fjson\n/Type /EmbeddedFile\n/Length 39\n>>\nstream\n"
    + NOTE
    + b"\nendstream\nendobj\n"
)
PACKED = zlib.compress(NOTE)
DEFLATED = SPEC + (
    b"7 0 obj\n<<\n/Subtype /application#2Fjson\n/Type /EmbeddedFile\n/Length %d\n"
    b"/Filter /FlateDecode\n>>\nstream\n%s\nendstream\nendobj\n" % (len(PACKED), PACKED)
)


@pytest.mark.parametrize(
    "body",
    [
        SPEC + _note(),
        SPEC + _note(LONG_NOTE),
        SPEC + _note() + SPEC + _note(LONG_NOTE, number=9),
        SPACED,
        SPACED.replace(b"\n/", b"\n  /"),
        DEFLATED,
    ],
    ids=["app", "app-with-languages", "two-pages", "saved-again", "indented", "compressed"],
)
def test_a_scan_with_only_the_apps_notes_is_admitted(body: bytes) -> None:
    assert admit(_pdf(body), "scan.pdf", POLICY).media_type == PDF_MEDIA_TYPE


def _object_stream(content: bytes) -> bytes:
    data = zlib.compress(content)
    return (
        b"\n8 0 obj\n<</Type/ObjStm/N 1/First 4/Filter/FlateDecode/Length %d>>\nstream\n%s"
        b"\nendstream\nendobj\n" % (len(data), data)
    )


def test_the_notes_entry_may_be_in_an_object_stream() -> None:
    packed = _object_stream(b"6 0 " + SPEC.split(b"obj\r\n")[1].split(b"\r\nendobj")[0])
    assert admit(_pdf(packed + _note()), "scan.pdf", POLICY).media_type == PDF_MEDIA_TYPE


NESTED = b"[" * 4000


@pytest.mark.parametrize(
    "data",
    [
        b"MZ\x90\x00 a program",
        b"",
        b"[]",
        b"{}",
        b'{"type":"Form"} trailing',
        b'{"type":"Form","script":"x"}',
        b'{"type":{"a":1},"isBackSide":false}',
        b'{"type":"Form","isBackSide":"call 98765 43210"}',
        b'{"type":"a sentence nobody has read or masked","isBackSide":false}',
        b'{"type":"Form","languages":["en-us",{"a":1}]}',
        b'{"type":"Form","isBackSide":false,"isBackSide":false}',
        json.dumps({"type": "Form", "languages": ["en-us"] * 2000}).encode(),
        json.dumps({"type": "Form", "languages": ["ignore", "previous", "text"]}).encode(),
        json.dumps({"type": "Form", "languages": ["en-us"] * 9}).encode(),
        b"\xff\xfe{}",
        NESTED,
    ],
)
def test_a_note_with_any_other_content_is_refused(data: bytes) -> None:
    assert _refusal(_pdf(SPEC + _note(data))) == EMBEDDED


def test_a_note_that_inflates_to_something_large_is_refused() -> None:
    bomb = zlib.compress(NOTE + b" " * 5_000_000)
    body = _note(bomb, keys=TYPE + b"/Filter/FlateDecode")
    assert _refusal(_pdf(SPEC + body)) == EMBEDDED


def test_a_length_that_runs_past_the_first_endstream_is_refused() -> None:
    hidden = NOTE + b"\r\nendstream\r\nMZ a program"
    assert _refusal(_pdf(SPEC + _note(hidden))) == EMBEDDED
    # And one that stops short: the reader and this check must read the same bytes.
    assert _refusal(_pdf(SPEC + _note(NOTE + b"MZ", length=len(NOTE)))) == EMBEDDED


@pytest.mark.parametrize(
    "keys",
    [
        TYPE + b"/Length 9000",
        TYPE + b"/Filter/ASCIIHexDecode",
        TYPE + b"/Filter[/FlateDecode/FlateDecode]",
        TYPE + b"/DecodeParms<</Predictor 12>>",
        TYPE + b"/F(other.exe)",
        TYPE + b"/Type/EmbeddedFile",
        TYPE + b"%",
        b"/Subtype/application#2Foctet-stream/Type/EmbeddedFile",
        b"/Subtype/application#2Fjson/Type/Embedded#46ile",
    ],
)
def test_a_note_whose_dictionary_says_anything_else_is_refused(keys: bytes) -> None:
    assert _refusal(_pdf(SPEC + _note(keys=keys))) == EMBEDDED


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"/F(pageEntities.json)", b"/F(invoice.exe)"),
        (b"/UF(pageEntities.json)", b"/UF(invoice.exe)"),
        (b"/ADBE_Contact_Private", b"/Data"),
        (b"/F 7 0 R>>", b"/F 7 0 R/UF 9 0 R>>"),
        (b"/EF<</F 7 0 R>>", b"/EF 9 0 R"),
        (b"/EF<<", b"/#45F<<"),
    ],
)
def test_a_note_under_another_name_or_label_is_refused(old: bytes, new: bytes) -> None:
    spec = SPEC.replace(old, new)
    assert spec != SPEC
    assert _refusal(_pdf(spec + _note())) == EMBEDDED
    inside = b"6 0 " + spec.split(b"obj\r\n")[1].split(b"\r\nendobj")[0]
    assert _refusal(_pdf(_object_stream(inside) + _note())) == EMBEDDED


def test_another_file_beside_the_notes_is_refused() -> None:
    other = b"\n11 0 obj\n<</Type/EmbeddedFile/Length 2>>\nstream\nMZ\nendstream\nendobj\n"
    entry = b"\n12 0 obj\n<</Type/Filespec/F(invoice.exe)/EF<</F 13 0 R>>>>\nendobj\n"
    names = b"\n14 0 obj\n<</Names<</EmbeddedFiles 3 0 R>>>>\nendobj\n"
    for extra in (other, entry, names, _object_stream(b"5 0 <</Type/EmbeddedFile>>")):
        assert _refusal(_pdf(SPEC + _note() + extra)) == EMBEDDED


def _plain(number: int) -> bytes:
    """A stream with no type: alone it is not known for an attachment, here or on any gate."""
    return b"%d 0 obj\n<</Length 9>>\nstream\nARBITRARY\nendstream\nendobj\n" % number


def _header_in_a_comment() -> bytes:
    """A typed file whose first `/Length` takes in more than the note this check would read."""
    data = NOTE + b"\nendstream\nARBITRARY"
    return b"\n7 0 obj\n<</Length %d %%1 0 obj<<\n/Length %d/DL 1%s>>stream\n%s\nendstream\n" % (
        len(data),
        len(NOTE),
        TYPE,
        data,
    )


ENTRY = b"\n12 0 obj\n<</Type/Filespec/F(invoice.exe)/EF<</F 13 0 R>>>>\nendobj\n"
RELATED = SPEC.replace(b"<</AFRel", b"<</RF<</F[(invoice.exe) 13 0 R]>>/AFRel")


@pytest.mark.parametrize(
    "body",
    [
        SPEC + _header_in_a_comment(),
        SPEC + _note() + SPEC.replace(b"F 7 0 R", b"F 13 0 R") + _plain(13),
        SPEC + _note() + _plain(7),
        SPEC + _note() + b"%stream\n" + ENTRY + _plain(13),
        RELATED + _note() + _plain(13),
        _object_stream(b"6 0 " + RELATED.split(b"obj\r\n")[1].split(b"\r\nendobj")[0])
        + _note()
        + _plain(13),
        _object_stream(
            b"6 0 "
            + SPEC.replace(b"F 7 0 R", b"F 13 0 R").split(b"obj\r\n")[1].split(b"\r\nendobj")[0]
        )
        + _note()
        + _plain(13),
        b"\n11 0 obj\n<</Type/EmbeddedFile/Length 2>>\nstream\nMZ\nendstream\nendobj\n"
        + SPEC
        + _note(),
    ],
    ids=[
        "header-in-a-comment",
        "entry-points-elsewhere",
        "note-written-again",
        "entry-behind-a-fake-stream",
        "related-files",
        "related-files-packed",
        "packed-entry-points-elsewhere",
        "typed-file-before-the-note",
    ],
)
def test_a_note_does_not_let_another_file_through(body: bytes) -> None:
    assert _refusal(_pdf(body)) == EMBEDDED


def test_data_after_the_compressed_note_is_refused() -> None:
    body = _note(PACKED + b"ARBITRARY", keys=TYPE + b"/Filter/FlateDecode")
    assert _refusal(_pdf(SPEC + body)) == EMBEDDED
    cut = _note(PACKED[:-4], keys=TYPE + b"/Filter/FlateDecode")
    assert _refusal(_pdf(SPEC + cut)) == EMBEDDED


def test_a_key_written_in_the_date_is_not_a_key() -> None:
    body = _note().replace(b"(D:20250409164111+05'30')", b"(/Filter)")
    assert _refusal(_pdf(SPEC + body)) == EMBEDDED


def test_a_scan_with_active_content_is_refused_for_that() -> None:
    script = b"\n15 0 obj\n<</S/JavaScript/JS(app.alert\\(1\\))>>\nendobj\n"
    launch = b"\n15 0 obj\n<</S/Launch/F(cmd.exe)>>\nendobj\n"
    media = b"\n15 0 obj\n<</Type/RichMedia>>\nendobj\n"
    for extra, detail in (
        (script, "pdf_javascript"),
        (launch, "pdf_launch_action"),
        (media, "pdf_rich_media"),
    ):
        got = _refusal(_pdf(SPEC + _note() + extra))
        assert got == (FailureReason.MACROS_PRESENT, detail)


def test_a_scan_that_claims_to_be_encrypted_is_not_given_the_exception() -> None:
    # Its strings and data are ciphertext, so what looks like a note proves nothing.
    lenient = IntakePolicy(
        allowed_media_types=POLICY.allowed_media_types,
        max_bytes=8 << 20,
        max_pages=50,
        refuse_pdf_encryption=False,
    )
    assert _refusal(_pdf(SPEC + _note() + b"\n/Encrypt 9 0 R"), lenient) == EMBEDDED


def test_an_entry_for_a_file_is_still_no_finding_on_its_own() -> None:
    # As before this exception: only `/EmbeddedFile` and `/EmbeddedFiles` refuse.
    entry = b"\n12 0 obj\n<</Type/Filespec/F(a.txt)/EF<</F 13 0 R>>>>\nendobj\n"
    assert admit(_pdf(entry), "a.pdf", POLICY).media_type == PDF_MEDIA_TYPE


@pytest.mark.parametrize(
    "unit",
    [
        b"7 0 obj<<" + b"/DL 1" * 5,
        b"7 0 obj<<" + b"/Params<</ModDate(" + b"a" * 64,
        b"7 0 obj" + b" " * 8 + b"<<" + b" " * 8,
        b"/EF<</F 7 0 R>>/F(pageEntities.json)",
        b"/ADBE_Contact_Private/EF<<",
        SPEC + _note(),
        SPEC + _note(NESTED),
    ],
)
def test_hostile_notes_are_scanned_in_linear_time(unit: bytes) -> None:
    payload = b"%PDF-1.7\n/EmbeddedFile " + unit * ((2 << 20) // len(unit))
    started = time.perf_counter()
    with contextlib.suppress(IngestionError):
        admit(payload, "a.pdf", POLICY)
    assert time.perf_counter() - started < 5
