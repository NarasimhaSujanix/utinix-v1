# Lens: the document ingestion pipeline

For ML engineers extending `backend/src/utinix/lens/`. Read this before adding an OCR handler,
a Docling handler, an embedder adapter, a reranker or a contextual-retrieval step.

Everything here was read out of the source and the unit tests, and every runnable snippet was
executed against the current code. The one exception is the `JsonRecordExtractor` in §4.2 and §6:
it is a worked example you create, not shipped code, so its run is shown for the shape, not as a
module you can import today.

---

## 1. What this is, and what it is not

Lens is the **index-build half** of a RAG platform for Indian electricity utilities. It turns a
stored object (a tariff order, a circular, a billing extract) into masked, citable, embedded
chunks in Postgres/pgvector.

Retrieval is hybrid — dense + sparse vectors plus a full-text leg, fused by RRF — so the
embedder must produce both legs. `Embedding` enforces that at the type level; see §5.

What exists today:

| Piece | File | State |
|---|---|---|
| Content sniffing | `internal/detect.py` | Done |
| Type router | `internal/registry.py` | Done |
| Text/Markdown/HTML/XML handler | `internal/extractors/text.py` | Done |
| CSV/TSV handler | `internal/extractors/tabular.py` | Done |
| Structure-aware chunker | `internal/chunks.py` | Done |
| Index-time injection screen | `internal/injection.py` | Done |
| Orchestrator | `internal/pipeline.py` | Done |
| Admin HTTP surface | `../api/ingestion.py` | Done |
| Every external dependency | `fakes.py` | **Fake** |

What is deliberately **not** built, and belongs to whoever reads this:

- **Docling** — born-digital PDF and DOCX structure extraction.
- **OCR** — PaddleOCR-VL-1.8 on vLLM, benchmarked at ~2 pages/s on an RTX 5080. The bake-off
  scripts live in `backend/src/utinix/lens/ocr_lab/`, which is excluded from ruff, pyright,
  the wheel and CI. It is a lab, not shipped code.
- **Email** (`message/rfc822`) and **archives** (`application/zip`, gzip, bzip2). `detect.py`
  already identifies all of these; no handler claims them, so today they quarantine as
  `unsupported_type`.
- A **Tika/Unstructured catch-all** behind every specialised handler.
- A per-chunk **contextual-retrieval** line (one small-LLM sentence situating the chunk in its
  document). See §5.3 for where it slots in and the invariant it must not break.
- The **reranker** (Qwen3-Reranker-0.6B). It is query-time, not ingest-time. See §5.2.

Every port is satisfied today by an in-memory fake in `lens/fakes.py`, chosen in
`backend/src/utinix/api/wiring.py`. Real adapters belong to other teams; that file names them.

---

## 2. The pipeline, stage by stage

The orchestrator is `internal/pipeline.py`. The whole flow is `_pipeline`, with a single error
handler in `ingest_object`.

```
fetch -> detect -> route -> extract -> normalize -> reject-if-empty -> screen
      -> mask -> chunk -> compare -> embed -> store -> audit
```

| # | Stage | Code | Notes |
|---|---|---|---|
| 1 | Fetch bytes | `deps.objects.fetch(job.object_ref)` | Lens never writes an object. A `KeyError` here is treated as transient — Relay may not have finished writing. |
| 2 | Detect | `detect_type(payload[:1024], job.filename)` | Magic bytes first (PDF signature searched in the first 1024 bytes), extension as tiebreak, a strict-decode textuality fallback last. A client-declared type is never trusted. |
| 3 | Route | `deps.registry.resolve(media_type)` | Returns candidates in registration order. Empty means `UNSUPPORTED_TYPE`. |
| 4 | Extract | `_extract(candidates, payload, _seed_meta(...))` | Tries each candidate; on `IngestionError` it falls through to the next. The **first** (most specific) typed failure is the one reported. Each `parse` runs in `asyncio.to_thread` so a slow handler does not block the event loop. |
| 4a | Normalize | `normalize_document(document)` | Runs after `check_text_layer` (which reads the raw text) and before the empty check, masking and chunking. Cleans every block (`clean_text`), then drops running headers and footers: short edge-of-page paragraphs whose digit-folded text is on at least 3 pages and at least 60 % of them, with numbers that are constant or track the page. |
| 5 | Reject if empty | `document.is_empty()` | A parse that yields only whitespace is a failure, not a success. |
| 6 | Screen | `scan_for_injection(document)` | Runs on the **parsed** document, before masking and before any embedding spend. |
| 7 | Mask | `_mask_document(deps.mask, document)` | Spans block boundaries (§2.1), and masks breadcrumbs and the title as well as block text. |
| 8 | Chunk | `chunk_document(masked)` | Takes a `MaskedDocument` only. |
| 9 | Hash + compare | `hashlib.sha256(masked.text())`, `deps.chunks.compare` | Keyed on the **masked** text and scoped to `(collection_id, doc_family_id)`. The same text in the same passages returns `SUCCEEDED` with the chunk count the family already holds and skips embed+store. The same text cut otherwise replaces the stored passages; the version keeps its id and period (see below). |
| 10 | Embed + store | `_embed_and_store(...)` | **One** embedding call for the whole document, then one write. |
| 11 | Audit | `_finish(...)` | Every path lands here, including an unexpected exception. Counts and ids only, never text. |

`_pipeline` raises on any failure; `ingest_object` catches and converts to a typed outcome, so
there is exactly one place where a job's state is persisted and audited. The hash is taken
**after** masking, not on the raw bytes: a hash of the original stored beside the masked text
would be a confirmation oracle — for a one-row CSV, anyone with read access could enumerate
candidate identifiers, rebuild the document and compare.

**Uploading the same file again** brings its stored passages up to date with the pipeline:

| `compare` answers | When | What happens |
|---|---|---|
| `NEW` | No version in force, or still to come, has this text | A new version is published |
| `CURRENT` | Same text, same passages | Nothing is written or embedded |
| `OUTDATED` | Same text, other passages (cut, pages, breadcrumbs, boxes or audience) | Passages replaced in place; audited as `document_refreshed` |

A replacement keeps the version's dates, even if the request gives others. A copy with no page
numbers, no boxes or no headings at all, where the stored passages have them, is `CURRENT` and
changes nothing, not even the audience: a plain-text copy never replaces a stored PDF or Word file.

**A file that now reads as other text is `NEW`**, for example a Hindi PDF first read without OCR.
Without a start date it becomes a new version. With the start date it already has, it is refused as
`backdated_version` and the stored text stays, because nothing here can tell whether the new
reading is the better one: OCR may be off this time, or a table's numbers unchecked.

```python
async def ingest_object(deps: IngestionDeps, job: IngestionJob) -> IngestionJob:
    """Run one job to completion. Never raises for a bad document; returns a typed outcome."""
```

### 2.1 Why masking runs before chunking

The design document chunks first. The implementation masks first, and this is the ordering
decision most worth understanding before you touch anything.

An Aadhaar number, a phone number or a consumer number **split across a chunk boundary matches
no pattern in either chunk**. `9876543210` cut into `98765` and `43210` is two innocuous runs of
digits. Masking after chunking therefore leaks the identifier into the store intact, and I-6 has
no unmask path to recover through — there is no inverse method on `MaskPort`, by design.

The regression test is explicit:

```python
async def test_an_identifier_split_across_a_chunk_boundary_is_still_masked() -> None:
    """Review Focus 1: masking runs on the document, before any chunk boundary exists."""
    payload = b"Contact 9876543210 regarding the above." + b" filler." * 500
    deps = _deps(payload=payload)
    await ingest_object(deps, _job())
    assert all("9876543210" not in chunk.text for chunk in _written(deps))
```

The ordering has a second payoff: because the document is masked first, chunk spans index into
**masked** text, which is exactly what answer-time quote verification needs anyway (I-4).

**Masking spans block boundaries, not just chunk boundaries.** Masking each block in isolation
only moves the leak: `<p>`, `<br>`, `<td>` and `<li>` are all block tags, so a page rendering as
`Aadhaar 1234 5678 9012` arrives as three separate blocks and a per-block masker never sees the
number. `_mask_document` therefore hands every block to `MaskPort.mask_blocks` at once. Shield
reads them as one text and redacts the part of each match a block holds, so the number is found
and every block keeps its kind, level, page and breadcrumb depth. There is no flattened
fallback and no loss of structure. `tests/unit/lens/test_mask_stage.py` (over `FakeMask`) and
`tests/unit/test_api_lens_mask_blocks.py` (over the real Shield) pin this.

Breadcrumbs and the title are masked too, not only block text: both are built from document
content and both are persisted beside the chunk, and the breadcrumb is rendered with every
citation, so an unmasked one is shown to a user, not merely stored.

Screening runs before masking for a different reason: masking removes identifiers, not injection
payloads, and screening early short-circuits the embedding spend on a document that is about to
be quarantined.

---

## 3. The data model

`internal/model.py`. Everything is a frozen, slotted dataclass. Chunking, masking, embedding and
storage are written against this model and never against a file format — which is why adding a
format is adding a handler and never a change to the pipeline.

### 3.1 `ParsedDocument` vs `MaskedDocument`

```python
@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """An extracted document, before masking. Never reaches the chunk store."""

    meta: DocumentMeta
    blocks: tuple[Block, ...] = field(default_factory=tuple)

    def text(self) -> str: ...
    def is_empty(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class MaskedDocument:
    """A document whose text has been through the masking port.

    Only this type may be chunked and stored. Build it with `as_masked()`; direct
    construction from outside the module raises `TypeError`.
    """

    meta: DocumentMeta
    blocks: tuple[Block, ...] = field(default_factory=tuple)
    redaction_count: int = 0
    provenance: object = None  # must be the module-private token; see as_masked()

    def text(self) -> str: ...


def as_masked(*, meta, blocks, redaction_count) -> MaskedDocument: ...
```

They carry nearly the same fields. They are two types anyway because **the type checker is the
first enforcement mechanism for I-6**: `chunk_document` accepts `MaskedDocument` and nothing
else, so "did this text go through Shield?" is answered by pyright in CI rather than by a
reviewer reading the call site. The runtime guard is the second: `MaskedDocument.__post_init__`
raises unless `provenance` is a module-private token that only `as_masked()` passes, so casting a
`ParsedDocument` into the masked type — the two are structurally identical and the type is
re-exported publicly — fails at construction rather than slipping through review. If you find
yourself wanting to build a `MaskedDocument` directly to skip a masking round-trip, that is the
hole both mechanisms exist to close — call `as_masked` from the masking stage, nowhere else.
`test_a_masked_document_cannot_be_built_without_going_through_as_masked` pins the guard.

Note the asymmetry: `is_empty()` is only on `ParsedDocument`, because emptiness is an extraction
outcome, checked once at stage 6.

### 3.2 `Block.path` — the breadcrumb

```python
@dataclass(frozen=True, slots=True)
class Block:
    """One structural unit of a document.

    `path` is the breadcrumb from the document root, e.g. ("Tariff Order 2026", "3", "3.2").
    It is what makes a retrieved chunk citable without re-reading the source.
    """

    kind: BlockKind
    text: str
    page: int | None = None
    path: tuple[str, ...] = ()
```

`BlockKind` is `HEADING | PARAGRAPH | TABLE | LIST_ITEM | CAPTION`. The chunker treats `TABLE`
specially (§7); the others are interchangeable to it today.

`TextExtractor._assemble` builds `path` by maintaining a heading stack, so a `## Section 3` under
a `# Order` gives body blocks `("Order", "Section 3")`. `TabularExtractor` sets `path` to
`(meta.title,)` when the seed meta has a title — but the pipeline deliberately seeds an **empty**
title (the only title available at extract time is the caller's filename, which must not reach
the store under I-1), so a CSV's rows currently get `path=()`. A real sheet title would have to
come from the object's own metadata, which no extractor reads yet; until one does, tabular
breadcrumbs are empty, and that is a known citation-quality gap, not a bug.

For a format with its own internal hierarchy (headings, a text layer, outline bookmarks), an
extractor that returns `path=()` produces chunks that cannot be cited. Populate it from the
document's own structure, never from the filename.

### 3.3 `Chunk.span` — the exact invariant

```python
@dataclass(frozen=True, slots=True)
class Span:
    """A half-open character range into a document's joined text."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Chunk:
    """One unit of retrieval, carrying everything a citation needs."""

    ordinal: int
    text: str
    breadcrumb: tuple[str, ...]
    page: int | None
    span: Span
```

The invariant, in one line, for **every** chunk without exception, overlap included:

```python
document.text()[chunk.span.start:chunk.span.end] == chunk.text
```

where `document.text()` is `"\n\n".join(block.text for block in document.blocks)` on the
`MaskedDocument` that was chunked. The chunker achieves this by building character ranges first
and slicing the text out of them second, never by concatenating strings.

This is not decoration. I-4 says every policy or regulation answer cites a verified quote or is a
typed refusal, and the verifier recovers that quote from the stored span. An approximately
reconstructed quote fails verification and the answer becomes a refusal. If you change the
chunker, `test_spans_match_the_chunk_text_even_with_overlap` is the test that must not go red.

`ordinal` is dense and zero-based across the whole document.

---

## 4. How to add a new extractor

This is the section that matters. A handler is a small, self-contained class; adding one touches
three files and never touches `pipeline.py`.

### 4.1 The Protocol

From `lens/ports.py`, verbatim:

```python
@runtime_checkable
class ExtractorPort(Protocol):
    """One format handler.

    `parse` receives a seed `DocumentMeta` (the media type, and an empty title — the title is
    taken from the document's own first heading afterwards and masked, never from the
    caller-supplied filename) and may return a document whose meta is enriched from the file's
    own contents. It raises `IngestionError` rather than returning a partial document.
    """

    @property
    def media_types(self) -> frozenset[str]: ...

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument: ...
```

Structural typing: you do **not** subclass `ExtractorPort`. You write a class with those two
members and pyright checks the fit at the registration site. `TextExtractor` and
`TabularExtractor` both do exactly this.

Three constraints that will bite you, read them before you design:

1. **`parse` is synchronous.** There is no `async def parse`. `_extract` calls it directly from
   an async coroutine, so anything slow inside it blocks the event loop. For OCR at ~2 pages/s, a
   50-page scan blocks the worker for ~25 seconds. Either the vLLM client call goes through
   `asyncio.to_thread` inside your adapter, or the ingestion worker runs one document per process
   — decide this deliberately and write it in an ADR. Making `ExtractorPort.parse` async is a
   legitimate alternative and also needs an ADR, because it changes every handler.
2. **Lens may not import `httpx`.** Only `utinix.cortex` and `utinix.relay` may (root
   `AGENTS.md`, enforced by `import-linter` once Cortex lands). An OCR or Docling handler that
   calls a model server must therefore take a **port** in its constructor — e.g.
   `def __init__(self, ocr: OcrPort)` with `OcrPort` declared in `lens/ports.py` and faked in
   `lens/fakes.py` — not instantiate a client. The reason is not purity: it is that the unit
   suite forbids network and database, so a handler holding a real client cannot be unit-tested
   at all.
3. **`parse` should raise `IngestionError`, not a bare library exception.** `ingest_object`
   catches `IngestionError` and `_DependencyDown` by name, and has a final `except Exception`
   that maps anything else to a `QUARANTINED` outcome with `reason=EXTRACTION_FAILED` and the
   exception's type name as the detail code — so an untyped `ValueError` from a third-party
   parser is still persisted and audited, not lost. That catch-all is a backstop, not a licence:
   it cannot tell a transient outage from a deterministic bug, so it quarantines terminally
   either way. Convert every library exception at the boundary into the right `IngestionError`
   (or let a transport error propagate per §4.5) so the document lands in the state it deserves.

### 4.2 A complete worked example

A JSON record handler. `detect.py` already maps `.json` to `application/json` and nothing claims
it, so this is a real gap. The shape generalises directly to OCR and Docling: claim types, parse,
emit blocks with `kind`, `path` and `page`, raise typed failures.

`backend/src/utinix/lens/internal/extractors/jsonrecords.py`:

```python
"""JSON record files: an array of flat objects, or one object.

Shaped like the tabular handler on purpose. A JSON export of a billing extract is a sheet in
different clothing, and flattening it into prose retrieves as badly as flattening a CSV would.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import cast

from utinix.lens.internal.extractors.text import decode
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({"application/json"})
DEFAULT_MAX_RECORDS = 50_000


def _render(record: Mapping[str, object]) -> str:
    """Render one record as `key: value` pairs, skipping blanks."""
    pairs = [f"{key}: {value}" for key, value in record.items() if str(value).strip()]
    return " | ".join(pairs)


class JsonRecordExtractor:
    """Handles JSON record files, one block per record, bounded by `max_records`."""

    def __init__(self, max_records: int = DEFAULT_MAX_RECORDS) -> None:
        self._max_records = max_records

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        text = decode(payload)
        try:
            loaded: object = json.loads(text)
        except json.JSONDecodeError as error:
            raise IngestionError(FailureReason.CORRUPT, "json_parse_failed") from error

        records: list[object] = (
            cast("list[object]", loaded) if isinstance(loaded, list) else [loaded]
        )
        if len(records) > self._max_records:
            raise IngestionError(FailureReason.TOO_LARGE, "record_cap_exceeded")

        breadcrumb = (meta.title,) if meta.title else ()
        blocks: list[Block] = []
        for record in records:
            if not isinstance(record, dict):
                raise IngestionError(FailureReason.EXTRACTION_FAILED, "record_not_an_object")
            rendered = _render(cast("Mapping[str, object]", record))
            if rendered:
                blocks.append(Block(kind=BlockKind.TABLE, text=rendered, path=breadcrumb))
        return ParsedDocument(meta=meta, blocks=tuple(blocks))
```

Four things in there are house style rather than taste:

- **Reuse `decode` from `extractors/text.py`.** It honours a BOM, tries UTF-8 strict, then cp1252,
  and raises `UNDECODABLE` rather than decoding with `errors="replace"`. Lossy decoding produces
  mojibake that parses cleanly, indexes cleanly, and is discovered only when a user reads an
  answer quoting garbage.
- **Bound the output.** The ingestion worker's memory budget is ~4 GiB. Without a cap, one
  exported sheet decides whether every other document in the batch gets ingested.
- **Return an empty `ParsedDocument` rather than raising on no records.** Stage 6 turns that into
  `EMPTY_DOCUMENT` centrally. `TabularExtractor` does the same for a header-only sheet.
- **The two `cast` calls exist for pyright strict.** `json.loads` returns `Any`, and
  `reportUnknownVariableType` is an error in this repo. Narrowing with `isinstance` then casting
  is the accepted pattern; `# type: ignore` without a reason in the same comment is banned.

For an OCR handler the same skeleton applies, with `page` populated per page and the model call
behind an injected port:

```python
class ScannedPdfExtractor:
    """Rasterises a scanned PDF and reads each page through the OCR port."""

    def __init__(self, ocr: OcrPort, *, max_pages: int = 500) -> None:
        self._ocr = ocr
        self._max_pages = max_pages

    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({"application/pdf", "image/png", "image/jpeg", "image/tiff"})

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        ...  # raise IngestionError(FailureReason.ENCRYPTED, "pdf_password_required") etc.
```

Note that `application/pdf` is also what a born-digital PDF sniffs as. Register Docling **before**
OCR so the cheap structural path gets first refusal, and have Docling raise
`IngestionError(EMPTY_DOCUMENT, ...)` on a page with no text layer so `_extract` falls through to
OCR. That fallthrough is the whole reason the registry returns an ordered tuple.

### 4.3 Where to register it

`lens/api.py`:

```python
def default_registry() -> ExtractorRegistry:
    """The handlers enabled by default.

    Specialised handlers are registered before general ones, because the registry resolves in
    registration order. Docling, OCR, email, archives and the catch-all join this list as
    they land, which is the whole point of routing by type.
    """
    return ExtractorRegistry((TextExtractor(), TabularExtractor()))
```

Add the import and the instance. **Order is the fallthrough policy** — specialised first, the
catch-all last. If your handler needs a constructor argument that only the composition root can
supply (an OCR port, a model alias), build it in
`backend/src/utinix/api/wiring.py::build_ingestion_deps` instead and pass a registry in, rather
than reaching for a global.

If the type is new to `detect.py`, add the signature or extension there too. Signatures are
checked longest-and-most-specific first; ZIP sits last among containers because DOCX, PPTX, XLSX
and ODF are all ZIPs.

### 4.4 The tests to write

`backend/tests/unit/lens/test_<name>_extractor.py`. No network, no database, no sleep — the
session aborts if `DATABASE_URL` is set. Mirror `test_tabular_extractor.py`; nine tests is the
going rate:

| Test | Asserts |
|---|---|
| claims its types | `media_types == frozenset({...})` |
| happy path | block `kind`, exact `text`, `path` |
| breadcrumb | `path` reflects document structure, not `()` |
| page number | `page` reaches the block, where the format has pages |
| empty input | `parse(b"", meta).is_empty()` — not an exception |
| malformed input | `IngestionError`, correct `reason` |
| undecodable bytes | `IngestionError`, `reason is UNDECODABLE` |
| bound exceeded | `IngestionError`, `reason is TOO_LARGE` |
| raggedness / partial input | degrades, does not crash |

Then one end-to-end case in `test_pipeline.py` proving the router reaches you, in the style of:

```python
async def test_a_csv_object_routes_to_the_tabular_handler() -> None:
    deps = _deps(payload=b"slab,rate\n0-100,4.5\n")
    result = await ingest_object(deps, _job(filename="tariff.csv"))
    assert result.state is JobState.SUCCEEDED
    assert _written(deps)[0].text == "slab: 0-100 | rate: 4.5"
```

Gate before you push: `make ci`, or for the backend alone, from `backend/`:

```bash
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run lint-imports
uv run pytest -m "not integration and not leak"
```

### 4.5 Which `IngestionError` for which failure

```python
class IngestionError(Exception):
    """Raised by a stage that cannot proceed. Carries a reason, never content."""

    def __init__(self, reason: FailureReason, detail_code: str = "") -> None: ...
```

`detail_code` is a short stable slug from a closed set you choose, so a failure can be logged,
counted and returned over HTTP without carrying content (I-1). Never put a filename, a snippet or
an identifier value in it. `test_the_failure_record_carries_no_document_text` checks this.

| Situation | Raise | Example `detail_code` |
|---|---|---|
| Bytes decode to nothing sensible in any candidate encoding | `UNDECODABLE` | `no_candidate_encoding` |
| File is structurally broken — bad ZIP central directory, truncated PDF xref, invalid JSON | `CORRUPT` | `json_parse_failed`, `pdf_xref_broken` |
| Password-protected or DRM'd | `ENCRYPTED` | `pdf_password_required` |
| Exceeds a bound your handler sets: pages, rows, records, bytes | `TOO_LARGE` | `row_cap_exceeded`, `page_cap_exceeded` |
| Parsed, but the library returned nothing usable (no text layer, blank scan) | `EMPTY_DOCUMENT` | `no_text_layer` |
| More than half of the pages are scans, stamped scans (a picture with only a signature stamp as text), text drawn as outlines, or garbled; OCR is not built, so they are refused. With half or fewer, those pages are skipped (counted in a metric) and the rest is indexed | `EXTRACTION_FAILED` | `needs_ocr` |
| A page is Indic text in a non-Unicode font (found by font name or by content) | `EXTRACTION_FAILED` | `legacy_font_needs_ocr` |
| Real text but under 5 word tokens a page | `EXTRACTION_FAILED` | `too_few_tokens_per_page` |
| Parser ran and failed for a reason none of the above describes | `EXTRACTION_FAILED` | `record_not_an_object` |
| Routed to you but you cannot handle this subtype after looking inside | `UNSUPPORTED_TYPE` | `zip_is_not_docx` |
| Your OCR or Docling **server** is unreachable or timed out | let `ConnectionError` / `TimeoutError` / `OSError` propagate — see below | — |

That last row is the subtle one. `_TRANSIENT_ERRORS = (ConnectionError, TimeoutError, OSError)`,
and `_dependency` converts those to a retryable `_DependencyDown` — **but only inside the stages
wrapped by it**, and extraction is not one of them. If your handler calls a model server, wrap
the call yourself and re-raise, or add a `_dependency("extract")` guard around `_extract` in
`pipeline.py` in the same PR. Do not swallow a model-server outage as `EXTRACTION_FAILED`: that
quarantines the document terminally and a human has to re-queue it by hand. §8 explains why the
split exists.

One kind of page goes to OCR without a row above: Hindi with spaces inside its words, as PDFium
reads a PDF printed by a browser at some font sizes. With OCR on, the vision model reads the page in
both lanes (line OCR cannot read Hindi), and a reading that fails refuses the document as for any
other page. Without a vision model nothing is refused: the damaged text is indexed as it is, and
search finds little of it. The metric `utinix_lens_pages_needing_ocr` counts these pages either way.

Do not write `except Exception: pass`, a bare `except`, or any catch that drops an error — ruff
BLE001 and S110 fail the build.

---

## 5. Where the model calls go

### 5.1 Embedding — `EmbedPort`

```python
@runtime_checkable
class EmbedPort(Protocol):
    """Cortex's embedding service. Called once per batch of chunks, never once per chunk."""

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]: ...


@dataclass(frozen=True, slots=True)
class Embedding:
    """One chunk's vectors.

    Both legs are required: the plan's retrieval is hybrid (dense + sparse fused with the
    full-text leg by RRF), so an embedder that returns only `dense` silently halves recall.
    """

    dense: tuple[float, ...]
    sparse: Mapping[int, float]
```

Both fields are mandatory. bge-m3 emits dense and sparse (lexical weights) from one forward pass;
an adapter that fills `sparse={}` compiles, passes its own tests, and quietly removes a whole
retrieval leg. `sparse` is `token_id -> weight`.

**The call site is `_embed_and_store` in `internal/pipeline.py`:**

```python
async def _embed_and_store(
    deps: IngestionDeps,
    job: IngestionJob,
    document: MaskedDocument,
    chunks: tuple[Chunk, ...],
    content_sha256: str,
) -> None:
    """One batched embedding call for the whole document, then one write."""
    embeddings = await deps.embedder.embed([chunk.text for chunk in chunks])
```

One call per **document**, not per chunk, with a regression test to keep it that way:

```python
async def test_chunks_are_embedded_in_one_batched_call() -> None:
    """One model call per chunk is the cost centre the plan warns about."""
    ...
    assert len(calls) == 1
    assert calls[0] > 1
```

The `zip(chunks, embeddings, strict=True)` that follows means **your adapter must return exactly
one `Embedding` per input text, in order.** A length mismatch raises `ValueError`, which is not
caught by `ingest_object` and escapes the pipeline.

Two things the port does not do, which your adapter must:

- **Sub-batching.** A 50,000-row CSV becomes 50,000 chunks and arrives as one `embed` call with
  50,000 strings. The port has no page size; split into GPU-sized micro-batches inside the
  adapter and concatenate in order.
- **Truncation policy.** Chunks are ~1800 characters by default (§7), comfortably inside bge-m3's
  8192-token window, but a `TABLE` block is never split and can be arbitrarily long
  (`test_a_table_block_is_never_split` passes a 5000-character table). Decide explicitly whether
  you truncate, and if so make it observable.

`FakeEmbedder` returns 8 dense dimensions derived from sha256. It is deterministic on purpose —
a fake whose vectors changed per process would make flaky tests look like retrieval bugs — but it
is not dimensionally representative. Do not assume 8 anywhere.

### 5.2 Reranking

**Nothing in the ingestion path.** Reranking is query-time: retrieve ~150 candidates by RRF, rerank
to ~20, pack the context. The implementation plan puts it in Lens as step 6 of the answer lane,
with Weave calling in — so Lens will grow a second, query-time half. The `lens/__init__.py`
docstring says so in plain words ("Retrieval, reranking and context packing are a later phase and
deliberately absent here"); today the package is index-time only.

So when it lands it belongs in Lens, but in a **new** module beside `internal/chunks.py` (say
`internal/rerank.py`), driven by a new `RerankPort` in `lens/ports.py`:

```python
# Not yet written. Sketch only.
@runtime_checkable
class RerankPort(Protocol):
    async def rerank(
        self, *, query: str, passages: Sequence[str]
    ) -> tuple[float, ...]: ...
```

Same rules as `EmbedPort`: scores aligned by index, batched by the adapter, and the Qwen3-Reranker
HTTP client lives in Cortex because Lens cannot import `httpx`. Do not attach a reranker to
`IngestionDeps` — it is not an ingestion dependency and putting it there would make every
ingestion worker load a model it never calls.

### 5.3 Contextual retrieval

The planned per-chunk line — a sentence from a small LLM situating the chunk in its document,
prepended before embedding — slots into **`_embed_and_store` in `internal/pipeline.py`**, between
`chunk_document` and `deps.embedder.embed`.

There is one hard constraint, and it is easy to get wrong:

> The contextual line may be **embedded** but must not become `chunk.text`.

`chunk.text` is bound by the span invariant of §3.3, and `StoredChunk.text` is what a citation
quotes. Prepending a generated sentence to it breaks
`document.text()[span.start:span.end] == chunk.text`, which breaks quote verification, which turns
grounded answers into typed refusals (I-4). It would also put model-generated text inside a quote
attributed to a tariff order.

So the shape is:

```python
# Sketch. StoredChunk has no `context` field today; adding one is part of the change.
contexts = await deps.contextualiser.describe(document=document, chunks=chunks)
embeddings = await deps.embedder.embed(
    [f"{context}\n\n{chunk.text}" for context, chunk in zip(contexts, chunks, strict=True)]
)
stored = tuple(
    StoredChunk(..., text=chunk.text, context=context, embedding=embedding)
    for chunk, context, embedding in zip(chunks, contexts, embeddings, strict=True)
)
```

That needs a `ContextualisePort` in `lens/ports.py`, a fake, a `context` field on `StoredChunk`,
a Vault column, and a budget line — it is one LLM call per chunk, the exact cost centre the plan
warns about, so batch per document and measure before enabling. It is also the first thing in
ingestion that would make the pipeline non-deterministic; the Proof gate will want that recorded.

---

## 6. Running it end to end against the fakes

No Docker, no Postgres, no model server. Run from `backend/`:

```bash
cd backend
uv run python path/to/snippet.py
```

```python
"""Run the Lens ingestion pipeline end to end against the in-memory fakes."""

import asyncio

from utinix.lens.api import IngestionDeps, IngestionJob, JobState, default_registry, ingest_object
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)

SOURCE = b"""# Tariff Order 2026

## 3. Domestic slabs

The rate for 0-100 units is 4.5 per unit. Contact 9876543210 for billing queries.
"""


async def main() -> None:
    objects = FakeObjectStore({"obj-1": SOURCE})
    store = FakeChunkStore()
    audit = FakeAudit()
    deps = IngestionDeps(
        objects=objects,
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=store,
        jobs=FakeJobStore(),
        audit=audit,
        registry=default_registry(),
    )

    job = IngestionJob(
        job_id="job-1",
        collection_id="col-1",
        object_ref="obj-1",
        doc_family_id="fam-1",
        state=JobState.PENDING,
        filename="tariff-order-2026.md",
    )

    finished = await ingest_object(deps, job)
    print(f"state={finished.state} chunks={finished.chunk_count} failure={finished.failure}")

    for chunk in store.stored_chunks():
        print(
            f"  [{chunk.ordinal}] breadcrumb={chunk.breadcrumb} "
            f"span=({chunk.span.start},{chunk.span.end}) "
            f"dense={len(chunk.embedding.dense)} sparse={len(chunk.embedding.sparse)}"
        )
        print(f"       {chunk.text!r}")

    print("audit:", audit.events)


asyncio.run(main())
```

Actual output:

```
state=succeeded chunks=2 failure=None
  [0] breadcrumb=('Tariff Order 2026',) span=(0,17) dense=8 sparse=3
       'Tariff Order 2026'
  [1] breadcrumb=('Tariff Order 2026', '3. Domestic slabs') span=(19,119) dense=8 sparse=3
       '3. Domestic slabs\n\nThe rate for 0-100 units is 4.5 per unit. Contact [REDACTED] for billing queries.'
audit: [AuditEntry(event='document_ingested', collection_id='col-1', doc_family_id='fam-1', chunk_count=2, redaction_count=1, failure=None)]
```

Read off it: the phone number is `[REDACTED]` before storage, `redaction_count` reached the audit
log while the number did not, breadcrumbs nest by heading depth, and spans are character ranges
into the masked document text.

To exercise a handler you are adding, pass your own registry instead of `default_registry()`.
Create `jsonrecords.py` from §4.2 first — it is a worked example, not shipped code:

```python
from utinix.lens.internal.extractors.jsonrecords import JsonRecordExtractor
from utinix.lens.internal.extractors.tabular import TabularExtractor
from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.registry import ExtractorRegistry

registry = ExtractorRegistry((JsonRecordExtractor(), TextExtractor(), TabularExtractor()))
```

With `filename="slabs.json"` and a payload of
`[{"slab": "0-100", "rate": 4.5}, {"slab": "101-200", "rate": 6.0}]`, that run gives:

```
succeeded 2 None
  0 () 'slab: 0-100 | rate: 4.5'
  1 () 'slab: 101-200 | rate: 6.0'
```

The breadcrumb is `()`, not `('slabs.json',)`: the pipeline seeds an empty title so the filename
never reaches the store (§3.2), and `JsonRecordExtractor` derives its breadcrumb from `meta.title`.

To exercise the worker loop rather than one job, create the job first and call `run_pending_job`,
which claims a `PENDING` job, sets it `RUNNING`, and ingests it:

```python
await deps.jobs.create(job, idempotency_key="k1")
result = await run_pending_job(deps)   # None when the queue is empty
```

The HTTP surface is `POST /admin/v1/ingestions` (202 + `job_id`, `Idempotency-Key` required),
`GET /admin/v1/ingestions/{job_id}`, `GET /admin/v1/ingestions/quarantine`. Contract:
`contracts/openapi/admin.yaml`, which is the source of truth — a contract test fails on drift
between it and the Pydantic models in `api/ingestion.py`.

---

## 7. Chunking parameters

```python
DEFAULT_TARGET_CHARS = 1800
DEFAULT_OVERLAP_CHARS = 200
BLOCK_SEPARATOR_LENGTH = 2  # len("\n\n"), how blocks are joined in MaskedDocument.text()

_SENTENCE_ENDINGS = (". ", "! ", "? ", ".\n", "\n")


def chunk_document(
    document: MaskedDocument,
    *,
    target_chars: int = DEFAULT_TARGET_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> tuple[Chunk, ...]:
    """Chunk an already-masked document, preserving structure and exact provenance."""
```

The pipeline calls `chunk_document(masked)` with **no overrides**, so today the defaults are the
production values. Making them configurable per collection is an open change.

| Parameter | Default | Unit | Effect |
|---|---|---|---|
| `target_chars` | 1800 | characters, not tokens | Upper bound for packing short blocks and for cutting a long one. ~450 English tokens; Devanagari and Tamil tokenize far worse, so the same 1800 characters can be 2–3× the tokens. |
| `overlap_chars` | 200 | characters | Each piece of a split block after the first starts `overlap_chars` earlier, so a sentence straddling a cut appears whole in one of them. Applies only **within** a split block, never across blocks. |
| `TabularExtractor(max_rows=...)` | 50,000 | rows | Not a chunking parameter, but it decides how many `TABLE` blocks — hence chunks, hence embedding cost — one sheet produces. |

Behaviour that is not obvious from the signature:

- **A `TABLE` block is never split and never packed with prose.** Splitting it loses the header
  that makes its rows meaningful, and packing it with prose buries it. A table chunk can therefore
  exceed `target_chars` without bound.
- **Blocks only pack together when `path` and `page` match.** Two paragraphs under different
  headings never share a chunk, so a chunk's breadcrumb is always unambiguous.
- **A heading joins the first text or table under it**, also when that text is a numbered
  sub-clause with its own breadcrumb ("3. Supersession" and "3.1 ..."). The chunk takes the
  sub-clause's breadcrumb. A heading stands alone only when nothing under it can take it.
- **A long block cuts at the last sentence ending before the limit**, falling back to a hard cut
  at `target_chars` when there is none — `test_prose_with_no_sentence_boundary_hard_cuts_at_the_target`
  pins `[300, 300, 300, 100]` for 1000 `x`s at `target_chars=300`. Without that fallback, text
  with no punctuation would degenerate into tiny chunks.
- A split piece is therefore at most `target_chars + overlap_chars` long. Measured at
  `target_chars=600, overlap_chars=120`: lengths `[579, 709, 709, ..., 598]`.

What to tune them against, in order of how much it will move the number:

1. **The eval set, not intuition.** Judge on Spark B against retrieval metrics on real tariff
   orders and circulars — recall@k and nDCG for the dense and sparse legs separately, since the
   two respond differently to chunk length, plus end-to-end answer groundedness. Langfuse is
   already in the stack for the traces.
2. **Quote verification pass rate (I-4).** Chunks too small to contain a whole citable clause
   push answers into typed refusals. That shows up as refusal rate, not as a retrieval metric.
3. **Reranker input budget.** Qwen3-Reranker-0.6B scores (query, passage) pairs; 150 candidates ×
   chunk length is the query-time GPU bill. Longer chunks mean fewer, more expensive pairs.
4. **Token count per character for Indian-language documents.** Verify with the actual bge-m3
   tokenizer, not an English rule of thumb, before concluding 1800 is safe for Hindi or Tamil.
5. **Clause structure.** Utility regulation is numbered clauses. A chunk that ends mid-clause
   cites badly however well it retrieves — inspect a sample by hand, not only by metric.

---

## 8. The failure taxonomy

```python
class FailureReason(StrEnum):
    """Why a document did not become chunks.

    Every reason is terminal (quarantine the document for human review) except
    `DEPENDENCY_UNAVAILABLE`, which means a downstream service was down and the job
    should be retried unchanged.
    """
```

| Reason | Job state | Retryable | Raised today by |
|---|---|---|---|
| `unsupported_type` | `QUARANTINED` | no | `_pipeline` when `registry.resolve` is empty |
| `empty_document` | `QUARANTINED` | no | `_pipeline`, for `is_empty()` and for zero chunks |
| `undecodable` | `QUARANTINED` | no | `extractors/text.py::decode` |
| `too_large` | `QUARANTINED` | no | `TabularExtractor` byte cap (before decode) and row cap |
| `injection_suspected` | `QUARANTINED` | no | `injection.py::scan_for_injection` |
| `corrupt` | `QUARANTINED` | no | nothing yet — for Docling/OCR/archive handlers |
| `encrypted` | `QUARANTINED` | no | nothing yet — for password-protected PDFs |
| `extraction_failed` | `QUARANTINED` | no | `ingest_object` catch-all for an untyped handler exception (§4.1); and reserved for a generic typed handler failure |
| `dependency_unavailable` | `FAILED`, then `QUARANTINED` past the cap | **yes, bounded** | `_dependency(...)` around fetch, dedup, mask, embed+store and audit |

`JobState.FAILED` is retryable; `JobState.QUARANTINED` is terminal and waits for a human, listed
at `GET /admin/v1/ingestions/quarantine`. A retryable failure is not retried forever:
`claim_pending` re-claims it while `job.attempts <= MAX_ATTEMPTS` (3), incrementing on each
claim, and the claim that pushes `attempts` past the cap quarantines it on its next failure — so
a job accrues exactly `MAX_ATTEMPTS` `FAILED` outcomes and then becomes visible, rather than
sitting `FAILED` in a state `list_quarantined` does not show. `test_a_retryable_failure_is_reclaimed_and_bounded`
pins this.

**Why the split exists.** A deterministic fault — corrupt file, wrong password, injection payload,
nothing extractable — will fail identically on every retry, so retrying wastes GPU and hides the
problem; a human must look at it. A dependency fault — SeaweedFS unreachable, Cortex down,
Postgres restarting — says nothing about the document, and the same bytes will ingest fine in ten
minutes. Collapsing the two lets one Cortex outage bury a day of good documents in a quarantine
queue nobody re-runs. The enum comment, the OpenAPI description and the `JobState` docstring all
say this independently; it is the most-repeated sentence in the layer.

The classification is structural, not heuristic:

```python
_TRANSIENT_ERRORS: tuple[type[Exception], ...] = (ConnectionError, TimeoutError, OSError)
_FETCH_ERRORS: tuple[type[Exception], ...] = (*_TRANSIENT_ERRORS, KeyError)
```

Deliberately narrow — anything broader would classify a bug in our own code as a retryable outage
and spin on it. `KeyError` is tolerated **only** at fetch, where it means "Relay has not finished
writing this ref"; anywhere else it is a bug.

No failure record carries content. `FailureRecord` is `(reason, detail_code, retryable)` and
`AuditEntry` is a closed type with no text-bearing field — `test_an_audit_entry_has_no_field_that_could_carry_text`
asserts that by field name, precisely so content cannot slip in later.

---

## 9. The layering rules, and why you should not route around them

Three rules shape every file above. Each has a reason that is about testability or safety, not
tidiness.

**Module walls.** `import-linter` enforces `api > application > domain > foundation`, and the
domain siblings `shield : lens : relay : cortex : keystone` must not import each other. Lens
therefore cannot `import utinix.shield` to mask, or `utinix.cortex` to embed. The reason is that
these layers are being built in parallel by different owners; a direct import makes Lens
unbuildable until Shield exists and untestable without it. `uv run lint-imports` is a CI gate.

**Port Protocols.** Every external dependency arrives as a `Protocol` in `lens/ports.py` with a
fake beside it in `lens/fakes.py`. The fakes are not mocks — a mock asserts that a call happened,
these behave the way the real adapter behaves — which is what makes the unit suite evidence about
the pipeline rather than about its own wiring. Only `vault` may import `sqlalchemy`/`psycopg`,
only `cortex` and `relay` may import `httpx`.

**The masked-type boundary.** `chunk_document` and `ChunkStorePort.write` accept only
`MaskedDocument`-derived data, so storing unmasked text is a type error rather than a review
finding. I-6 has no unmask path; a leak is permanent.

Everything under `lens/internal/` is private. Other layers import `utinix.lens.api` only, which is
why `api.py` re-exports the model types, the chunk type, the ports and `default_registry`.

---

## 10. Known gaps and sharp edges

Signal for whoever picks this up, not complaints. The list of findings that an end-of-branch
review raised and this change closed is in the PR; what follows is what is still open, plus a
note on two places where the resolution is partial.

**Still open:**

1. **`DocumentMeta.page_count` is never populated.** Both current extractors leave it `None` and
   neither enriches `meta`, even though `ExtractorPort`'s docstring says a handler "may return a
   document whose meta is enriched from the file's own contents". A PDF handler will be the first
   to exercise that path.

2. **`CORRUPT` and `ENCRYPTED` are never raised anywhere in `src/`.** They are a vocabulary
   waiting for the Docling, OCR and archive handlers (`EXTRACTION_FAILED` is now raised, by the
   `ingest_object` catch-all). This is expected, but nothing in the code says so — confirm by
   grepping before assuming a handler sets them.

3. **Tabular breadcrumbs are empty.** Because the pipeline seeds an empty title (§3.2), a CSV's
   rows carry `path=()`. Sheet-level provenance needs a title from the object's own metadata,
   which no extractor reads yet. A citation-quality gap, tracked, not a correctness bug.

4. **`FakeEmbedder` uses 8 dense dimensions.** Deterministic and well-justified, but anyone
   eyeballing it for a sense of scale will be off by two orders of magnitude from bge-m3's 1024.

5. **A dedup hit and a genuine ingest are still the same audit event.** A hit now reports the
   chunk count the family already holds (not `0`, which under-reported an indexed document), but
   both audit as `document_ingested` (a refresh has its own event). A distinct `deduplicated`
   event or flag would let operators tell "we already had this" from "we indexed it just now"; today they cannot.

**Partially resolved — read the code before relying on it:**

1. **`ExtractorPort.parse` is still synchronous.** `_extract` now wraps each call in
   `asyncio.to_thread`, so a slow handler no longer blocks the event loop — the immediate hazard
   is gone. The design question it raised is not: whether to make the port `async` (touching every
   handler) rather than thread per call is still worth an ADR before the first OCR/Docling handler,
   because threading a GPU-bound client has its own limits.

2. **An untyped handler exception is caught, but bluntly.** `ingest_object` now maps any
   non-`IngestionError`, non-`_DependencyDown` exception to a `QUARANTINED` `EXTRACTION_FAILED`
   outcome, so nothing escapes unaudited. But the catch-all cannot distinguish a transient outage
   a handler failed to wrap from a deterministic bug, so a wrapped `_dependency` around a model
   call inside the handler (§4.5) is still the right thing — the backstop only guarantees the job
   is recorded, not that it is recorded retryably.
