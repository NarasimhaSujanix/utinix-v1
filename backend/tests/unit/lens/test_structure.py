"""Clause and heading structure for flat text: plain text and PDF page text.

The unit tests read the structure stage directly; the end-to-end ones go through
`ingest_object` and read what reached the chunk store.
"""

from __future__ import annotations

import time
from datetime import date

import pytest

from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    IngestionDeps,
    ParsedDocument,
    ingest_object,
)
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.normalize import normalize_document
from utinix.lens.internal.registry import ExtractorRegistry
from utinix.lens.internal.structure import (
    ENERGY_UNITS,
    UNIT_AFTER,
    clause_lines,
    clause_match,
    clause_number,
    nest_path,
    structure_plain,
)
from utinix.lens.ports import IngestionJob, JobState

HINDI_CHAPTER = "\u0905\u0927\u094d\u092f\u093e\u092f"
HINDI_CLAUSE = "\u0916\u0902\u0921"


def _doc(text: str, page: int | None = 1, media: str = "application/pdf") -> ParsedDocument:
    return ParsedDocument(
        meta=DocumentMeta(title="", media_type=media, page_count=page),
        blocks=(Block(BlockKind.PARAGRAPH, text, page),),
    )


class _Pdf:
    def __init__(self, document: ParsedDocument) -> None:
        self._document = document

    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({"application/pdf"})

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        del payload, meta
        return self._document


async def _ingest(extractor: object, filename: str, payload: bytes) -> FakeChunkStore:
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": payload}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=ExtractorRegistry((extractor,)),  # type: ignore[arg-type]  # one fake extractor
        today=lambda: date(2026, 12, 22),
    )
    job = IngestionJob(
        job_id="j1",
        collection_id="c1",
        object_ref="o1",
        doc_family_id="fam1",
        state=JobState.PENDING,
        filename=filename,
    )
    await deps.jobs.create(job, idempotency_key="k-structure")
    result = await ingest_object(deps, job)
    assert result.state is JobState.SUCCEEDED
    assert isinstance(deps.chunks, FakeChunkStore)
    return deps.chunks


async def test_plain_text_clause_headings() -> None:
    text = "3 General Conditions\nSupply is given on request.\n\n3.1 Security Deposit\n\nPaid once."
    store = await _ingest(TextExtractor(), "c.txt", text.encode())
    crumbs = [c.breadcrumb for c in store.stored_chunks()]
    assert ("3 General Conditions", "3.1 Security Deposit") in crumbs


def test_units_are_not_clause_numbers() -> None:
    assert clause_number("11 kV Consumers") is None
    assert clause_number("100 kVA and above") is None
    assert clause_number("11 Consumers") == "11"
    assert clause_number("3.2 Domestic") == "3.2"
    assert clause_match("10 % rebate is allowed") is None


@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        (
            "The demand charges for category HT-\n2 Industrial consumers\nare revised as below.\n"
            "Tariff for LT-\n3 Commercial\nshall apply from the date of this order.",
            ["category HT-2 Industrial consumers", "Tariff for LT-3 Commercial shall"],
        ),
        (
            "Approved ARR for FY 2023-\n24 Retail Supply Tariffs\nare notified herewith.",
            ["FY 2023-24 Retail Supply Tariffs"],
        ),
    ],
)
def test_hyphen_wrap_is_never_a_clause_boundary(raw: str, kept: list[str]) -> None:
    document, _ = normalize_document(_doc(raw))
    assert len(document.blocks) == 1
    assert document.blocks[0].path == ()
    for text in kept:
        assert text in document.blocks[0].text


def test_a_numbered_clause_after_a_sentence_still_splits() -> None:
    raw = "The rate is revised.\n2 Industrial consumers pay the HT rate.\n"
    assert len(clause_lines(raw)) == 2


@pytest.mark.parametrize("unit", ["kWh", "MWh", "GWh", "kVArh", "kVAh", "MU", "kVA", "MW", "units"])
def test_one_unit_list_for_clauses_and_long_numbers(unit: str) -> None:
    # The clause reader and any "<number> <unit>" reader share one list. The shield-side
    # long-number exemption lives in another layer and reads its own copy (ADR 0001 walls).
    assert UNIT_AFTER.match(f" {unit} and above")
    assert unit.lower() in ENERGY_UNITS.split("|") or unit.lower() == "units"
    assert clause_match(f"123 {unit} of energy sold") is None
    assert UNIT_AFTER.match(" unitsx") is None  # not a unit word: no exemption
    assert clause_match("123 unitsx of energy sold") is not None


REGULATION = [
    [
        "1. Short title",
        "These regulations come into force on the date of their publication.",
        "2. Definitions",
        "In these regulations, consumer means any person supplied with electricity.",
        "3. Security deposit",
        "Two months of average billing is collected as security deposit.",
    ],
    [
        "4. Late payment surcharge",
        "A surcharge of 1.25 percent per month applies after the due date.",
    ],
]


async def test_pdfium_text_gets_clause_sections_with_pages() -> None:
    blocks = tuple(
        Block(BlockKind.PARAGRAPH, "\n".join(lines), number)
        for number, lines in enumerate(REGULATION, start=1)
    )
    document = ParsedDocument(
        meta=DocumentMeta(title="", media_type="application/pdf", page_count=2), blocks=blocks
    )
    store = await _ingest(_Pdf(document), "regs.pdf", b"%PDF-1.7 body")
    chunks = store.stored_chunks()
    by_crumb = {c.breadcrumb: c for c in chunks}
    assert ("2. Definitions",) in by_crumb, list(by_crumb)
    late = by_crumb[("4. Late payment surcharge",)]
    assert late.page == 2
    assert "1.25 percent" in late.text
    assert not any("consumer means" in c.text and "Two months" in c.text for c in chunks)


def test_every_block_keeps_its_page_after_splitting() -> None:
    blocks = tuple(
        Block(BlockKind.PARAGRAPH, "\n".join(lines), number)
        for number, lines in enumerate(REGULATION, start=1)
    )
    document = ParsedDocument(
        meta=DocumentMeta(title="", media_type="application/pdf", page_count=2), blocks=blocks
    )
    structured = structure_plain(document)
    assert len(structured.blocks) > len(blocks)  # the page text was split
    for block in structured.blocks:
        assert block.page == (2 if "surcharge" in block.text else 1), block.text


def test_page_level_text_is_split_at_clauses_but_keeps_sub_items_and_wrapped_numbers() -> None:
    page = (
        "TARIFF ORDER 2024-25\n1. Short title\nThese regulations extend to the State.\n"
        "2. Definitions\n2.1 Consumer means any person supplied with electricity under\n"
        "30 of the Act, and includes an applicant.\n(a) a domestic consumer;\n"
        "(b) a commercial consumer.\n2.2 Licensee means the distribution company.\n"
        "10 % rebate is allowed for prompt payment."
    )
    doc = structure_plain(_doc(page))
    headings = [b.text for b in doc.blocks if b.kind is BlockKind.HEADING]
    assert headings == ["1. Short title", "2. Definitions"]
    paths = {b.path for b in doc.blocks}
    assert ("2. Definitions", "2.1") in paths
    assert ("2. Definitions", "2.2") in paths
    consumer = next(b for b in doc.blocks if b.text.startswith("2.1"))
    assert "30 of the Act" in consumer.text
    assert "(b) a commercial consumer." in consumer.text
    assert all(b.page == 1 for b in doc.blocks)
    assert "10 % rebate" in next(b for b in doc.blocks if b.text.startswith("2.2")).text


def test_hindi_chapter_and_clause_words_are_headings() -> None:
    text = (
        f"{HINDI_CHAPTER} 1 \u0938\u093e\u092e\u093e\u0928\u094d\u092f\n"
        "\u092f\u0939 \u0928\u093f\u092f\u092e \u0932\u093e\u0917\u0942 \u0939\u0948\u0964\n"
        f"{HINDI_CLAUSE} 2 \u092a\u0930\u093f\u092d\u093e\u0937\u093e\u090f\u0901\n"
        "\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e \u0915\u093e \u0905\u0930\u094d\u0925"
        "\u0964"
    )
    doc = structure_plain(_doc(text))
    headings = [b.text for b in doc.blocks if b.kind is BlockKind.HEADING]
    assert len(headings) == 2, [b.text for b in doc.blocks]
    assert headings[0].startswith(f"{HINDI_CHAPTER} 1")


@pytest.mark.parametrize(
    ("text", "first", "second"),
    [
        (
            "Tariff schedule for the year 2024-\n3. Security Deposit\nThe deposit is two months.",
            "Tariff schedule for the year 2024-",
            "3. Security Deposit",
        ),
        (
            "The Commission orders as under-\n1. Energy charges are revised.\n2. Fixed charges.",
            "The Commission orders as under-",
            "1. Energy charges are revised.",
        ),
    ],
)
def test_a_dotted_clause_after_a_hyphen_line_still_splits(
    text: str, first: str, second: str
) -> None:
    parts = clause_lines(text)
    assert parts[0] == first, parts
    assert parts[1].startswith(second), parts


@pytest.mark.parametrize(
    "text",
    [
        "Retail supply tariff for FY 2023-\n24 Retail tariff applies to all categories.",
        "The consumers under HT-\n2 Industrial category pay the demand charge.",
        "The categories are LT-\nI and LT-II.",
    ],
)
def test_a_wrap_hyphen_without_a_dotted_clause_is_still_merged(text: str) -> None:
    assert len(clause_lines(text)) == 1


def test_a_document_with_structure_is_left_as_it_is() -> None:
    marked = ParsedDocument(
        meta=DocumentMeta(title="", media_type="application/pdf", page_count=1),
        blocks=(
            Block(BlockKind.HEADING, "Intro", 1, ("Intro",)),
            Block(BlockKind.PARAGRAPH, "1. Not a split\n2. Not a split", 1, ("Intro",)),
        ),
    )
    assert structure_plain(marked) is marked


def test_a_running_header_is_dropped_not_made_a_heading() -> None:
    blocks = tuple(
        Block(BlockKind.PARAGRAPH, text, page)
        for page in range(1, 5)
        for text in ("CHAPTER 3 TARIFFS", f"{page}. Body clause {page} text is here.")
    )
    document = ParsedDocument(
        meta=DocumentMeta(title="", media_type="application/pdf", page_count=4), blocks=blocks
    )
    normalized, dropped = normalize_document(document)
    assert dropped == 4
    assert not any("CHAPTER 3" in b.text for b in normalized.blocks)


def _paths(text: str) -> list[tuple[str, ...]]:
    return [b.path for b in structure_plain(_doc(text)).blocks]


def test_a_parent_is_always_a_numeric_prefix_of_its_child() -> None:
    paths = _paths("4 Intro\nBody of four.\n3.2 Wrong Parent\nBody.\n7.1.1 Jump Deep\nBody.")
    assert ("4 Intro", "3.2 Wrong Parent") not in paths
    assert ("3.2 Wrong Parent",) in paths
    assert ("7.1.1 Jump Deep",) in paths
    assert not any("4 Intro" in p and len(p) > 1 for p in paths)


def test_a_missing_level_is_not_invented() -> None:
    paths = _paths("3 General\nSupply on request.\n3.2.1 Deep Clause\nBody text here.")
    assert ("3 General", "3.2.1 Deep Clause") in paths
    assert not any(x == "3.2" for p in paths for x in p)


def test_siblings_replace_each_other() -> None:
    paths = _paths("3 General\nBody one.\n3.1 First\nBody a.\n3.2 Second\nBody b.")
    assert ("3 General", "3.2 Second") in paths
    assert not any(p[-2:] == ("3.1 First", "3.2 Second") for p in paths)


@pytest.mark.parametrize(
    "line",
    [
        "1. January 2024 order",
        "15 March 2024 Order",
        "1.5 Lakh Subsidy",
        "2.50 Per Unit",
        "4 Lakh Rupees",
        "1 Jan 2024",
        "5 crore Rupees",
        "192.168.0.127 Host",
        "1.2.3.4 Version",
        "2 RS Fifty",
    ],
)
def test_dates_amounts_and_addresses_are_not_clauses(line: str) -> None:
    assert clause_number(line) is None
    doc = structure_plain(_doc(f"Intro sentence here.\n{line}\nMore text follows."))
    assert [b.kind for b in doc.blocks] == [BlockKind.PARAGRAPH]


def test_a_date_after_a_sentence_end_does_not_split() -> None:
    parts = clause_lines(
        "The order was made. 1. January 2024 was notified.\n1. January 2024 was it."
    )
    assert len(parts) == 1
    assert len(clause_lines("The order was made.\n1. January 2024 was notified.")) == 1


def test_three_level_clauses_and_schedule_headings_stay() -> None:
    assert clause_number("10.2.3 Version Notes") == "10.2.3"
    doc = structure_plain(_doc("Schedule of Tariff\nRates follow below."))
    assert [b.text for b in doc.blocks if b.kind is BlockKind.HEADING] == ["Schedule of Tariff"]


def test_hostile_input_stays_linear() -> None:
    started = time.perf_counter()
    for text in ("1." * 50_000, "1.1" * 50_000, "\n".join(["1. Aa"] * 20_000), "(" * 50_000):
        structure_plain(_doc(text))
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize(
    "media",
    [
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/html",
        "application/json",
        "application/xml",
        "text/markdown",
    ],
)
def test_documents_with_their_own_structure_are_never_clause_split(media: str) -> None:
    document = _doc("1. Short title\nBody text of the clause.\n2. Definitions\nMore.", media=media)
    assert structure_plain(document) is document
    normalized, _ = normalize_document(document)
    assert len(normalized.blocks) == 1
    assert normalized.blocks[0].path == ()


async def test_plain_text_keeps_line_breaks_and_joins_wrap_hyphens() -> None:
    payload = (
        b"The Commission reviews consump-\ntion each year\nunder the order.\n\nNext paragraph."
    )
    meta = DocumentMeta(title="", media_type="text/plain")
    parsed = TextExtractor().parse(payload, meta)
    assert (
        parsed.blocks[0].text == "The Commission reviews consump-\ntion each year\nunder the order."
    )
    normalized, _ = normalize_document(parsed)
    assert "consumption each year under the order." in normalized.blocks[0].text
    store = await _ingest(TextExtractor(), "w.txt", payload)
    stored = store.stored_chunks()
    joined = normalized.text()
    for chunk in stored:
        assert chunk.text == joined[chunk.span.start : chunk.span.end]
    assert "consumption" in " ".join(c.text for c in stored)


@pytest.mark.parametrize(
    ("line", "number"),
    [
        ("3.3 A licensee shall pay", "3.3"),
        ("3 A licensee shall", "3"),
        ("3. A Licensee shall", "3"),
        ("230 V supply", None),
        ("5 A fuse", None),
        ("5 A", None),
        ("440 W Load", None),
    ],
)
def test_single_letter_units_are_not_confused_with_words(line: str, number: str | None) -> None:
    assert clause_number(line) == number


def test_a_sub_item_title_nests_and_replaces_its_sibling() -> None:
    path = ("3 Tariffs",)
    for title in ("3.2 Rates", "(a) Domestic", "(b) Commercial"):
        path = nest_path(path, title)
    assert path == ("3 Tariffs", "3.2 Rates", "(b) Commercial")
