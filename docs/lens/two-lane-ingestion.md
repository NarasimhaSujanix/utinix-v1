# Lens two-lane ingestion: what is built, what is not

Status of the Lens layer against `LENS_IMPLEMENTATION_PLAN.md` (milestones M0 to M9), on branch
`feat/KN-06-lens-two-lane-ingestion` (cut from `lens/port-final`). Lens code is in
`backend/src/utinix/lens`; this page is the map.

For the workflow with diagrams, the technology at each step, and measured throughput and read
quality, read `lens-pipeline.pdf` next to this file (its source is `lens-pipeline.html`).

## The shape

One pipeline, two profiles. A job carries `IngestionJob.profile` (`chat` or `knowledge`) and the
profile only chooses settings (`lens/internal/profiles.py`). No stage has a second implementation.

```
fetch -> intake gate -> route -> extract -> page limit -> OCR ladder -> text-layer check
      -> normalize -> empty check -> dates -> injection screen -> mask -> chunk -> compare
      -> embed -> claim check -> store -> audit
```

| | Chat | Knowledge |
|---|---|---|
| File size | 25 MiB | no limit (for now) |
| Pages | 50 | no limit (for now) |
| Passages | 2,000 (what Vault keeps for one chat file) | no limit |
| Passages the injection screen flags | left out | stored |
| Filename | required and checked | checked when given |
| Encrypted PDF | refused at the gate | left to the parser (owner passwords) |
| Deadline | 60 s, then a typed `timeout` (terminal) | 900 s plus 20 s for each page OCR reads, then a retry |
| Layout parser (Docling) | skipped | used when its flag is on |
| OCR order | line OCR, vision model on failure | vision model, line OCR on failure |
| Chunks | page-bounded | a clause is joined across a page break |
| Table digits read by the vision model | not checked | cross-checked against line OCR |

"No limit" removes the caps on the file's own size and page count. The bomb guards (what a small
archive or image may expand to) stay on in both lanes; they are not size limits. Two bounds
remain that are not policy: one frame of the parser-child protocol carries under 4 GiB, and the
parser child has a memory cap (3 GiB) and a deadline, both typed refusals.

## Built in this change

| Module | What it does | Plan |
|---|---|---|
| `internal/filename.py` | Filename safety: decoded forms, double extensions, null bytes, traversal, ADS colon, reserved names, bidi controls, length. Generated storage names. | M3.2 |
| `internal/intake.py` | The intake gate. Type by signature, extension and declared type must agree, archives refused, zip-bomb caps read from the directory before anything is inflated, Office encryption, VBA, Excel 4.0 macro sheets, ActiveX, remote templates, PDF encryption, JavaScript, XFA forms, launch actions, embedded files (also inside compressed object streams), image pixel cap, page cap. | M3.2, M3.4 |
| `internal/profiles.py` | The two profiles, `PIPELINE_VERSION`, `idempotency_key(sha256, profile, pipeline_version)`. | M4.2, M2.5 (key only) |
| `internal/docir.py` + `contracts/docir/docir.schema.json` | The intermediate format, a strict codec, conversion to and from the pipeline's model. Contract test holds schema and code together. | M1.1 |
| `internal/ocr.py` | PaddleOCR-VL reply to DocIR (reading order, page boxes, tables as grids with spans expanded); line OCR reply to DocIR (reading order, paragraphs). Replies are untrusted and validated by hand. | M5.2, M5.3 |
| `internal/ocr_quality.py` | Per-page gate: empty, garbled, confidence, script sanity, runaway repetition, table shape; a page score. | M5.1 |
| `internal/ladder.py` | Per-page routing, one escalation, blank pages. A few unreadable pages are left out and named (Knowledge); more refuse the file with the pages listed. | M5.1, M5.4 |
| `internal/crosscheck.py` | Digit cross-check of vision-model tables against line OCR. Findings hold counts and a box, never a digit. | M5.5 |
| `internal/extractors/pdf_render.py` | PDF page to greyscale PNG through PDFium, with pixel and side caps. A page that cannot fit them at 72 dpi is refused (`pdf_page_too_large`). | M5 |
| `internal/chunks.py` (`join_pages`) | A clause is kept whole across a page break, cited to the page it starts on. | M6.2 |
| `internal/pipeline.py` | Gate before any parser, profile settings, OCR ladder before the text-layer check, terminal chat deadline, `pipeline_version` and `extractors` stamped on every document. | M4.2, M6.7 (stamp only) |
| `ports.py`, `fakes.py` | `OcrPort`, `PageRenderPort`, `PageImage`, `OcrPage`, `OcrRegion`; `FakeOcr`, `FakePageRenderer`. | M5 |
| `internal/failures.py` | Refusal reasons of plan section 5.3; `FailureRecord.pages`. | M1.3 |
| `contracts/openapi/admin.yaml` | The new reasons in `IngestionFailure.reason`. | M1.3 |
| `api/ingestion.py`, `api/lens_adapters.py` | Filename checked at submit (422 with a slug); a scanner-blocked object is `malware_found`. | M3 |
| `utinix_server/lens_worker.py` | The worker starts on Windows (no loop signal handlers there). | portability |
| `backend/scripts/lens_ocr_replay.py` | Replays saved OCR replies through adapter, DocIR, gate and cross-check with no server. | M0 |

### Added to finish the pipeline end to end

| Where | What it does |
|---|---|
| `utinix_server/parser_child.py`, `parser_sandbox.py` (`SandboxedPageRenderer`) | PDF pages are drawn for OCR in the sandboxed child, like parsing. Each picture that comes back must be a PNG of the page and size asked. |
| `cortex/ocr.py` (`HttpOcrReader`), `cortex/ports.py` (`OcrReaderPort`), `cortex/fakes.py` | The HTTP client to the OCR service. An outage (unreachable, timeout, 429, 503) is told apart from a page the reader failed on (422). No proxy from the environment; nothing of the page in an error or a log. |
| `api/lens_adapters.py` (`CortexOcr`, `build_attachment_deps`) | Cortex's readers as Lens's `OcrPort`; the Chat lane's ports. |
| `utinix_server/parser_registry.py`, `lens_worker.py` | Flag `UTINIX_LENS_OCR` (off by default), `UTINIX_OCR_URL`, `UTINIX_OCR_CONCURRENCY`, `UTINIX_OCR_LANGUAGES`. A wrong value stops start-up. |
| `deploy/lens/` | The OCR service, the Lens worker image, a compose file, pinned weights, a runbook. Line OCR runs on the CPU by default and was also run on the GPU (RTX 5080, `-sm120` image): faster for Chat, no gain for Knowledge on one card. |
| `internal/ocr_quality.py` | Two more page checks: a cycle of tokens repeated many times (a vision model in a loop) and words run together (line OCR that lost the spaces). |
| `internal/ladder.py` | A reading that passes but holds almost no text makes the ladder try the other reader, and the fuller reading is kept. |
| `internal/profiles.py`, `pipeline.py` | Knowledge adds 20 s to the job deadline for each page OCR has to read, so a long scan is not failed by a fixed deadline on every retry. |
| `internal/pipeline.py` (`read_attachment`) | The Chat lane as one call, for the worker that stores chat attachments (below). |
| `api/knowledge_uploads.py`, `contracts/openapi/admin.yaml` | `POST /admin/v1/uploads`: a knowledge file from the console into quarantine, checked by the intake gate first. |
| `web/admin` (`IngestionLabels.ts`, `ingestions.ts`) | Labels for the new refusal reasons; an unknown reason is shown as a generic failure, never blank. |

## How other teams use Lens

**Knowledge (admin console, converse-admin).** Two calls, both in `contracts/openapi/admin.yaml`:

1. `POST /admin/v1/uploads`, `multipart/form-data` with one part `file`. Needs the knowledge owner
   or platform admin role. Answers `201 {object_ref, name, media_type, size_bytes}`, or a problem
   whose `code` is the refusal reason (`type_not_allowed`, `macros_present`, `too_large`, ...).
2. `POST /admin/v1/ingestions` with that `object_ref`, the collection and the dates in force.
   Then poll `GET /admin/v1/ingestions/{job_id}`. The job waits for the virus scan by itself.

The upload is bounded by what one Vault object holds (200 MB), not by Lens. The body is held in
memory, two uploads at a time; a streamed upload to the object store is Vault's to add.

**Chat files in the two file flows (ADR 0035, #593).** With `UTINIX_FILE_FLOW=normal` the Lens
worker reads no chat file. With `lens` it reads one waiting chat file before each knowledge job,
through `read_attachment` below:

- The chat file is finished before the knowledge job is claimed, so that job keeps its whole
  deadline. A chat file waits for the knowledge job already running.
- Vault stores no injection flags for a chat's passages, so a flagged passage is left out and
  counted in `Attachment.flagged_count`. A quoted correction ("for '...' read '...'") that trips
  the screen is left out too. A file with nothing else left is `injection_suspected`.
- A refusal is stored as the code in `ChatFile.error` (`contracts/openapi/chat.yaml`). The chat
  app's message for each code is in `web/chat/src/lib/chatFileErrors.ts`.

Read time of 29 real files (PDF and text, 0.01 to 14.5 MB) through the worker's own step, with
the sandboxed parsers, bge-m3 on an RTX 5080 and line OCR on the CPU of a Windows PC:

| Result | Files | Seconds |
|---|---|---|
| Read | 25 | median 0.4, p95 38, longest 45 |
| Refused `too_many_pages` | 3 | under 1 |
| Refused `timeout` | 1 | 60 |

The queue and stores were fakes, so waiting for the virus scan and the queue is not included. Not
yet measured on the Spark (#557).

**Chat attachments (Weave, ADR 0023).** The attachment worker of ADR 0023 step 7 owns the rows,
the chat-scoped chunk store and the route. For the reading it should call Lens once, instead of
calling parsers and the masker itself:

```python
from utinix.api.lens_adapters import build_attachment_deps
from utinix.lens.api import AttachmentUnavailable, IngestionError, read_attachment

deps = build_attachment_deps(embedder=cortex, registry=parsers.registry, ocr=ocr_deps)  # once
try:
    read = await read_attachment(deps, payload, filename=name, declared_media_type=mime)
except IngestionError as refusal:        # terminal: show refusal.reason, never retry
    ...
except AttachmentUnavailable as outage:  # a service is down: outage.stage; may be retried
    ...
# read.chunks: masked text, breadcrumb, page, boxes, flags and the embedding of each chunk
```

That one call is the whole Chat lane: the intake gate (25 MiB, 50 pages, type by signature,
macros, bombs), sandboxed parsers, OCR, normalisation, the injection screen, masking that sees an
identifier split across blocks, chunking and embedding, under a 60 s deadline. The worker on
`origin/feat/lens-attachment-worker` does not have the gate, OCR, the injection screen or
cross-block masking, and it imports `lens.internal`. `registry` must be the sandboxed one from
`utinix_server.parser_registry.worker_parsers`: a user's file must not be parsed in the API process.

Already on `lens/port-final` before this change: sandboxed parsers (DOCX reader, Docling behind a
flag, PDFium, pypdf, XLSX, PPTX), in-process text, CSV, JSON, XML; text-layer quality check;
normalisation and running-line removal; clause structure; effective dates and supersession;
injection screen with per-chunk flags; masking before chunking; structure-aware chunking with
page boxes; exact dedup on masked text (the same text again refreshes passages that changed);
typed failures; retryable against terminal states; claim check before store; audit.

### How long a chat file takes

Measured on 2026-12-29 through `read_attachment` in the worker's container, one file at a time, on
one PC with an RTX 5080 (not the Spark), against the 60 s deadline (#593). Uploading and the virus
scan come on top.

| Pages | Text PDF | Scanned PDF |
|---|---|---|
| 1 | under 0.1 s | 2.0 s |
| 5 | 1.2 s | 8.2 s |
| 10 | 2.1 s | 14.7 s |
| 25 | 2.4 s | 38.3 s |
| 50 | 4.2 s | refused after 60 s (`timeout`) |

A photo of handwriting took 2.1 s and a short Word file 0.5 s. A scan costs about 1.5 s a page, so
on this PC the deadline allows about 39 scanned pages, fewer than the 50 the lane accepts.

## OWASP File Upload Cheat Sheet

| Rule | Where |
|---|---|
| Allowlist of extensions | `IntakePolicy.allowed_media_types`; extensions follow from it |
| Validate input before the extension | `check_filename` on every percent-decoded form, at submit and at the gate |
| Double extensions, null bytes, case, alternate executable extensions | `filename.py` |
| Do not trust Content-Type | the declared type can add a refusal, never an admission |
| File signature validation | signature, then the container's own parts |
| Filename: generated name, length limit, restricted characters | `generated_name`, 200 characters, 255 bytes |
| File size limit | `max_bytes` (chat 25 MiB) |
| Zip bombs: limits after decompression | entry, unpacked-size and ratio caps from the central directory |
| ZIP files not recommended | every archive is `archive_not_supported` |
| Macros, PDF JavaScript, embedded objects | `macros_present` with a named detail |
| Images: resource limits | pixel cap from the header; nothing is decoded |
| Storage outside the web root, download by id | Vault object store (not Lens) |
| Authentication and authorisation | Keystone and the API (not Lens) |
| CSRF | BFF session (not Lens) |
| Antivirus | Vault scan worker; Lens waits for its verdict and never parses a blocked object |
| Content disarm and reconstruct | not built. Lens never serves an original back; anything that does must |

## What the gate cannot promise

The gate reads bytes and never parses a file, because it runs in the worker that holds
credentials. When it cannot tell what a reader would see, it refuses. These limits remain:

- **Broken PDF syntax.** A reader that forgives stray tokens inside a dictionary can be shown an
  object stream the gate does not recognise. The lasting fix is to look for active content with
  the real parser, inside the sandbox. That is not built.
- **Encrypted PDFs in Knowledge.** An object stream that does not inflate is taken for ciphertext
  and passed over. Streams that do inflate are searched, so only claiming to be encrypted does
  not get plain content through.
- **Honest files it refuses.** A title such as `(HTML/JavaScript basics)` reads as JavaScript. A
  PDF with an attachment is refused even when the attachment is harmless (PDF/A-3, some RFCs).
  The one exception is the small page note the Adobe Scan app embeds (`internal/pdf_notes.py`),
  let through after its dictionary and its content are checked.
- **Attachments it does not see.** An embedded file is found by its `/Type /EmbeddedFile` or the
  `/EmbeddedFiles` name tree. The type is optional in PDF, so an attachment that hangs on a page
  and leaves it out is not refused. Lens never opens attachments.
- **Cost.** A PDF full of object keywords takes about 1 to 1.5 s per 8 MiB, and a small file can
  inflate up to 256 MiB before it is stopped (about 3 s). Knowledge has no size cap to bound this.

OCR has limits of its own:

- **Unverified tables are only recorded.** When line OCR is missing, unreadable or too poor to be
  evidence, `LadderResult.checks` marks the table as not checked and the document is accepted.
  Nothing reads those findings yet: there is no metric and nothing in the admin UI.
- **Large scans in Knowledge.** There is no OCR page limit. The deadline grows by 20 s for each
  page OCR reads, so a long scan can finish; if a retry is needed it still starts again from the
  first page until stages are saved.
- **Pictures inside slides and Word files are an extra.** PNG and JPEG pictures in a PPTX or DOCX
  go to OCR and their text is put where the picture sits (`internal/pictures.py`). Icons, rules,
  pictures shown smaller than 0.6 inch, pictures repeated three times or more, and other formats
  (GIF, BMP, TIFF, EMF, WMF) are not sent. A picture no reader reads well, or whose table numbers
  disagree, is left out and counted (`picture_unread`); it does not refuse the document. Only a
  file that is nothing but pictures is refused when none could be read (`low_quality` /
  `picture_quality`, or `extraction_failed` / `needs_ocr` with OCR off). Chat reads at most 50
  pictures, the largest first, for at most 25 s; the rest are counted as `picture_not_sent`.
  A PPTX parsed by Docling reports no pictures.
- **Only ruled tables in a text PDF become table rows.** The PDFium reader finds a table by its
  drawn grid (`extractors/pdf_tables.py`) and writes each body row as `Header: value | ...` with
  its page and box, the same shape as a Word or OCR table. Every character of the grid must land
  in exactly one cell; a table in any doubt is left as the flat lines it was. Tables with no
  grid (aligned columns, inner rules only, dashed rules) stay flat, and a table continued on the
  next page is a new table there with its first row as header. On 29 sample PDFs (1,028 pages):
  63 tables on 47 pages, 229,323 words before and after, 3.4 to 3.8 ms a page. Docling stays off.

## Not built, and who it waits on

| Gap | Plan | Waits on |
|---|---|---|
| OCR on Spark A. The code path is complete and runs on a development machine; the flag stays off because the two OCR models have no entry on the model budget sheet, and the sheet has no room today. | M5 | lead and Cortex: a budget entry; Bedrock: arm64 images (PaddlePaddle publishes x86-64 only) |
| The chat lane in the product. `read_attachment` is built and tested. The route and the worker step are in place behind `UTINIX_FILE_FLOW=lens` (ADR 0035); the default stays `normal` until the lead rules on #455. The chat app's part is #596. | M4 | lead (#455), converse-chat (#596) |
| Chat size limits disagree. Lens admits 25 MiB; Vault's attachment port and its SQL check allow 20 MiB a file; `POST /api/v1/uploads` on `main` allows 50 MB. | M4 | lead: one number; Vault and the API follow it |
| Idempotency by content hash at submit. The key helper exists; the queue still keys on the client's `Idempotency-Key`. | M2.5 | Vault queue |
| Saved stage outputs and resume; per-stage deadlines. | M2.3 | Vault `ingest_stage_run` |
| Held state, the screen. Built end to end below the UI (ADR 0032): a Knowledge document whose table numbers disagree is read to the end, masked, embedded and stored as a draft version that search and dedup do not see (migration `0021_ingestion_held`); the job ends `held` with the page, box and counts of each table. `GET /admin/v1/ingestions/held`, `GET .../{job_id}/findings`, `POST .../accept` and `POST .../reject` are for a knowledge owner; accept makes the draft the version in force without reading the file again. Missing: the admin page, and showing the owner the page itself. Nothing records who uploaded a file yet, so "the uploader may not accept" is in the SQL but cannot bite. | M6.5, M5.5 | converse-admin; Vault owner to review the migration |
| `FailureRecord.pages` is not persisted. The audit entry carries it; the queue row and the API response do not. | M5.4 | Vault column, contract |
| Near-duplicate detection. | M6.4 | Vault |
| `scanner_unavailable`, `signatures_stale`. The reasons exist and are retryable; nothing raises them yet. | M3.3 | Vault scan worker |
| An upload control in the admin console. The endpoint and the labels exist; no page calls the endpoint yet. | M3 | converse-admin |
| Quarantine and clean buckets. | M3.1 | Vault |
| GPU admission, metrics labels for OCR findings, dashboards, runbooks, Proof gates. | M5.6, M8, M9 | Cortex, Pulse, Proof |

## Decisions taken here (need an ADR before merge)

1. The pipeline and the profiles stay in Lens behind ports. The plan marks moving the orchestrator
   to the application layer as "confirm"; nothing here needs it.
2. New values in `IngestionFailure.reason`, and the new `held` value in `IngestionState`, are a
   contract change: `breaking` label and ADR. No job can be `held` until Vault has a held store.
3. A digit mismatch in Knowledge is held for an owner where Vault has a held store
   (`IngestionDeps.held_store`), and fails closed as `low_quality` / `digit_mismatch` where it
   has none. Chat never holds: nobody owns a chat file.
   A page no reader could read does not cost a Knowledge file its other pages: up to one page in
   five (`max_unread_share`, 200 pages at most) is left out and marked `not_read` or
   `script_not_read` in the Read Quality report, which is saved before the passages are. The file
   is still refused where there is no report store, when more pages than that failed, when no
   other page holds text, when a version of the document is published already (it stays, whether the new reading is a new
   file or an owner's re-read: a clearer scan replaces it), and always in Chat. Blank pages do not
   count towards the five. No passage runs over a missing page, and text after the gap does not keep
   the part and clause names from before it: the next ones may start on the missing page. With OCR
   off no reader tries a page, so nothing is left out this way: such a page is marked `not_read`
   and the file is published, as before.
4. Knowledge has no file-size or page limit for now; Chat is 25 MiB and 50 pages.
5. A type outside the allowlist is now `type_not_allowed` at the gate (was `unsupported_type`
   after routing), and a name that disagrees with the bytes is `type_mismatch`.
6. A page no route could read, whose own text layer holds text, fails the document. It is not kept
   as a blank page.
7. A line-OCR reading that failed the quality gate is not used against a table. The table is
   recorded as not checked.
8. An OCR table with text outside its cells (a caption, a second table) or spans that cannot be
   followed is not read as a grid. The page goes to the next route.
9. OCR sits behind `UTINIX_LENS_OCR`, off by default, and its client is in Cortex without a
   catalogue entry: the OCR service does not speak vLLM's API. A budget-sheet entry is needed
   before the flag is turned on on a Spark.
10. `POST /admin/v1/uploads` is a new admin route (a contract addition, not a breaking change). It
    runs the intake gate in the API process; the gate reads bytes and never parses.
11. Knowledge adds 20 s of deadline for each page that needs OCR.
12. The Chat lane is offered as a function (`read_attachment`), not as a queue profile: ADR 0023's
    attachment table already tracks chat files, so no migration is needed.

## The `paddleocr-vl-test` bench

A Docker bench for PaddleOCR-VL 1.8: a vLLM server for the vision model (GPU) and a pipeline client
with layout detection on CPU, scoring character error and missed or extra numbers (Indic digits and
Indian grouping understood). It is x86-64 and Linux containers only, so on this Windows machine it
needs WSL2 with GPU passthrough; it does not run on the arm64 Sparks as built. Its `output/` folder
holds no results yet.

The reply shape Lens parses was checked against 64 real pages saved by the OCR lab
(`backend/src/utinix/lens/ocr_lab/tests/output/impl-plan`, git-ignored): all 64 parse, all 72 tables
rebuild as grids, 190 running headers and footers are labelled and dropped, and every page passes
the quality gate. Those pages are English and born-digital, so they say nothing about Hindi accuracy
or digit accuracy on scans. Accuracy against an answer key was measured later on synthetic scans
(English, Hindi, Odia and number tables); the results and the four defects it found are in
[ocr-accuracy-synthetic.md](ocr-accuracy-synthetic.md). Real scans still need the golden set (M0, M9.2).
The line-OCR reply shape (`rec_texts`, `rec_scores`, `rec_boxes`, `rec_polys`) was checked against
real replies of the OCR service in `deploy/lens`.

```
cd backend
uv run python scripts/lens_ocr_replay.py <folder of saved page results> --hints hi,en
```

## Running the checks

Windows or Linux, from `backend/`:

```
uv sync --extra parsers
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run lint-imports
uv run pytest -m "not integration"
```

On Windows three tests outside Lens fail for a reason that is not this change: they assert POSIX
file modes (`pulse/test_alerting.py` twice, `test_synth_runtime.py`). The parser sandbox has no
memory cap on Windows (no `RLIMIT_DATA`, no `/proc`); the deadline still applies. Production is
Linux.

On Linux (x86-64, Python 3.13, a container without Docling) nothing fails. The arm64 Sparks have not been tried.
