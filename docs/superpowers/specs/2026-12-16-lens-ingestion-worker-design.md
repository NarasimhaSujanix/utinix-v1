# Design: Lens ingestion worker ("ingest this file")

Date: 2026-12-16
Owner: Narashimha (Lens, `@SujanixPvtLtd/lens`)
Status: Approved 2026-12-16. Implementation plan: [../plans/2026-12-16-lens-ingestion-core.md](../plans/2026-12-16-lens-ingestion-core.md)

> **One deviation, made during planning:** §7.2 orders the stages chunk → mask. The plan reverses
> them to mask → chunk, because an identifier split across a chunk boundary matches no pattern in
> either chunk and would reach the store unmasked (an I-6 breach). Masking first also makes chunk
> spans index into masked text, which is what §7.2 stage 8 already requires.

## 1. Intent and why

The platform answers questions from a governed document corpus. Nothing can be answered that was
not first ingested, so this pipeline is the backbone the rest of the product stands on: every
citation, every permission check and every supersession decision depends on what this worker wrote.

Teammates integrate it as a service. For now they need exactly one capability: **"ingest this
file."** Retrieval/search is explicitly later work.

The why, in one line: make document ingestion a reusable, privacy-safe, citation-grade backbone
that other teams can call without knowing how parsing works.

## 2. Goals

1. Accept **any file type** — including scanned/image input via OCR — and either ingest it or fail
   it loudly into quarantine. Never silently half-ingest.
2. Expose an **asynchronous** ingest API: accept → return job id → report status.
3. Produce **citation-grade** output: structure-aware chunks with provenance (document, section,
   clause, page) and exact quotable text, because answers must cite a verified quote (I-4).
4. **Mask before anything is indexed** — no unmasked identifier reaches the chunk store (I-6).
5. Be **idempotent and re-ingestible**: same bytes twice is a no-op; new bytes for the same logical
   document become a new version.
6. Be **observable without content** (I-1) and operable (retries, quarantine, metrics).
7. Run as a container on K8s inside the ingestion worker's memory budget.
8. Sustain batch ingestion of the corpus off-peak. OCR is the known bottleneck.

## 3. Non-goals

- **Search / retrieval / rerank API.** Later work.
- **Ingestion sources** — upload, Windows file share, watched bucket. **Relay owns these**
  (Joel, Ajith). This worker starts *after* Relay hands off a stored object.
- **The publication state machine** (draft → approved → effective, two-person approval).
  Out of scope; see 7.6. Audience groups are **inherited from the collection**.
- The retrieval SQL function and permission predicate (Vault owns it).
- Answer generation and answer-time quote verification (Weave).
- Choosing the embedding model (Cortex owns the catalogue).

## 4. Anti-goals (failure even if it "works")

- Any unmasked identifier in the chunk store, index, logs or traces.
- Writing to Postgres or calling model servers directly, bypassing Vault/Cortex ports — this breaks
  the module walls and the single-retrieval-path guarantee.
- Swallowing a parse error so a document lands with empty or partial text. A half-ingested document
  is worse than a failed one, because the corpus looks complete and answers wrong.
- Chunks without provenance, which make a verified quote impossible.

## 5. Constraints

### 5.1 Inherited (not negotiable here)

- **Module walls** (`import-linter`): `lens` is a domain layer. Only `vault` imports
  `sqlalchemy`/`psycopg`; only `cortex`/`relay` import `httpx`. Domain peers never import each other
  — they talk through `ports.py` Protocols. The worker is a composition root (`apps/worker/`), the
  same image as the API with a second entrypoint, separate because parsing has a different memory
  profile.
- **Layer shape**: `__init__.py` (responsibility + owner docstring), `api.py`, `ports.py`,
  `fakes.py`, `internal/`.
- **Stack**: Python 3.13, uv, FastAPI, Pydantic v2, pytest, ruff, pyright strict, import-linter.
- **Contracts first**: the ingest API is defined in `contracts/openapi/admin.yaml` before
  implementation; clients are generated, never hand-written.
- **Invariants**: I-1 (no content in telemetry), I-2 (identity from the verified session only),
  I-4 (verified quote), I-5 (permissions in retrieval SQL — ingestion must attach audience groups),
  I-6 (masking at ingress, no unmask path — see 5.2), I-11 (CERT-In log retention).
- **Banned**: bare/blanket `except`, swallowed errors, `print`, `requests`, mocking the DB for
  retrieval logic, new dependencies without a licence check (ADR 0002).
- **Process**: one feature ID per PR, **≤400 changed lines**, branches live ≤2 days, a code owner
  who is not the author approves. This design is an **epic** and must decompose accordingly.
- **Resources**: every Spark keeps ≥30 GiB free; the ingestion worker's budget is ~4 GiB.
  OCR runs **batch on Spark B**; Spark A is production serving only.
- **Owners of what this depends on**: Vault = Indra, Shield = Kartick, Cortex/Forge = Lourdu Raju,
  Relay = Joel/Ajith.

### 5.2 Two approvals this design requires before it can merge

These are decided (below) but need sign-off that this author cannot self-grant:

1. **Phase exception.** The repo is at **P0**; the plan schedules OCR (PaddleOCR-VL) and
   supersession at **P1**. We are deliberately building all file types, OCR included, now
   (§6 decision). That needs a **phase exception plus `size/large-ok`** from `@SujanixPvtLtd/leads`.
2. **I-6 exception ADR for raw retention.** We retain the original unmasked file (§7.2 stage 2).
   That needs a written ADR and **Shield-owner (Kartick) sign-off**.

## 6. Approaches considered

**A. Docling-centric (plan-minimal).** One engine for everything it supports, PaddleOCR-VL as its
OCR plug-in. Simplest, smallest surface, closest to the plan.
*Rejected*: "all file types" stays aspirational — tabular data, email, archives and exotic formats
degrade or fail, conflicting with goal 1.

**B. Type-router + specialized extractors — CHOSEN.** Detect type, dispatch to the best handler,
normalize into one document model, quarantine what cannot be parsed.
*Chosen because*: it is the only approach satisfying both hard requirements — every file type, and
graceful behaviour on every edge case — while keeping Docling's citation-grade structure for the
documents that actually get cited. It is a superset of A. Cost accepted: most code, most tests.

**C. Unstructured/Tika-first (broad but shallow).** One broad library as the front door.
*Rejected*: weaker clause/table provenance undermines I-4, worse CVE history, diverges from the
plan's parser choice.

**Scope decision:** all file types including OCR land in this epic (not deferred to P1), under the
phase exception in 5.2.1.

## 7. The design

### 7.1 API surface

```
POST /admin/v1/ingestions        -> 202 { job_id }    (Idempotency-Key required)
GET  /admin/v1/ingestions/{id}   -> { state, stats, failures[] }
GET  /admin/v1/ingestions/quarantine -> { items[] }   (minimal listing, for the admin SPA)
```

Request body (not raw bytes — Relay has already stored the object):

| Field | Meaning |
|---|---|
| `collection_id` | required; the collection being ingested into. **Audience groups are inherited from it.** |
| `object_ref` | required; the stored object Relay produced |
| `doc_family_id` | optional; the logical document this is a new version of. If absent, inferred from a stable source path + title. |
| `effective_from` / `effective_to` | optional override; otherwise extracted from the document |

Identity comes from the verified session only (I-2), never the body.

### 7.2 Stages

```
accept -> persist raw -> detect type -> route to extractor -> normalize
       -> structure chunk -> contextualize -> injection scan -> mask
       -> embed (dense + sparse) -> store -> audit
                        |
                 (any failure) -> quarantine + typed failure on the job
```

1. **Accept.** Size/type caps; `Idempotency-Key` makes a retry a no-op.
2. **Persist raw.** The original is retained under hard controls: encrypted at rest, a restricted
   bucket role, a retention clock, and **every read audited**. This is the I-6 exception in 5.2.2 —
   it exists so a parse can be re-run and extraction audited against the original.
3. **Detect type.** Content sniffing (magic bytes) first; filename extension only as a tiebreak.
   Never trust a client-declared content type.
4. **Route.** Registry maps detected type → ordered handlers (7.3).
5. **Normalize.** Every handler returns the same `ParsedDocument`, so all downstream code is
   format-blind.
6. **Chunk + contextualize.** Clause-level chunks with a breadcrumb (title › section › clause ›
   effective date). Tables stay whole. Each chunk keeps its exact source span.
   **A 50–100-token context line is generated per chunk by the Swift model tier** (Contextual
   Retrieval). This is one model call per chunk: it must be batched, rate-limited and retried, and
   it dominates ingest cost.
7. **Injection scan.** Corpus documents are semi-trusted — scan once at index time and quarantine
   for human review rather than indexing a prompt-injection payload.
8. **Mask.** Through Shield's port. The store accepts only the masked type.
   **Chunk spans index into masked text**, so answer-time quote verification matches what is stored
   and a span cannot act as an unmask hint.
9. **Embed.** Batched through Cortex's port, producing **dense *and* sparse** vectors (bge-m3), plus
   the text column that feeds the BM25/full-text leg.
10. **Store.** Chunks + dense + sparse + full-text + audience groups (from the collection) +
    validity range, through Vault's port, in one transaction.
11. **Audit.** Append-only, content-free record of what was ingested.

### 7.3 The type router

A handler is a Protocol (`ExtractorPort`) declaring the types it claims and a `parse()` returning
`ParsedDocument`. The registry resolves type → ordered candidates and falls through on failure:

| Class of input | Handler | Notes |
|---|---|---|
| Born-digital PDF, DOCX, PPTX, ODF | Docling | clause tree, tables whole, provenance |
| Scanned PDF / images (PNG, JPG, TIFF) | PaddleOCR-VL on vLLM, **Spark B batch** | OCR; Indic scripts |
| Spreadsheets, CSV/TSV | tabular handler | rows/headers as structure, not prose |
| HTML / XML / Markdown / plain text | text handler | boilerplate stripped |
| Email (EML/MSG) + attachments | email handler | body, then recurse into attachments |
| Archives (ZIP/TAR) | expander | bounded depth and total size, then recurse |
| Everything else | Tika/Unstructured catch-all | breadth, lowest structure fidelity |
| Unparseable, encrypted, corrupt, empty | **quarantine** | typed failure, listed for review |

Adding a format = adding a handler plus fixtures. No pipeline change.

### 7.4 Idempotency, dedup, versioning

- Dedup key: content `sha256` + source identity. Same bytes, same source → no-op.
- Same `doc_family_id`, new bytes → a **new version**; the previous version's validity range closes,
  so superseded text stops being retrievable as current without being deleted.
- Re-parsing a retained raw object is always permitted (audited per 7.2 stage 2).

### 7.5 Failure handling

Per-file isolation: one bad file never fails a batch. Retries with backoff for transient faults
(model server down, object store blip); immediate quarantine for deterministic faults (corrupt,
encrypted, unsupported). Every failure carries a **typed** reason on the job, surfaced in status.
No `except Exception: pass` anywhere.

### 7.6 What this worker does *not* decide

Chunks are written with audience groups inherited from their collection. This worker does **not**
run a draft → approved → effective transition. **Open dependency:** someone must own that
transition and confirm whether chunks are retrievable immediately on ingest or only after a
publish step. Raised with the leads; it does not block this design.

### 7.7 Performance

- OCR is the bottleneck: measured **~2 pages/s** for PaddleOCR-VL on the dev box (RTX 5080, layout
  forced to CPU because PaddlePaddle rejects Blackwell sm_120).
- Second cost centre: the per-chunk context call (7.2 stage 6) — one Swift-tier generation per
  chunk. Batch it and run it off-peak.
- Levers: route born-digital away from OCR entirely; batch embeddings; bound worker concurrency to
  the ~4 GiB budget; heavy batches off-peak on Spark B.
- Corpus sizing: P0 ≈ 40 documents across 2 collections, "tens of thousands of chunks". The real
  utility corpus is warned to be scanned and poor quality — the **share of scanned pages** is the
  number that decides whether ~2 pages/s matters, and it must be measured early.
- **Images are multi-arch** (arm64 + x86): production is GB10 arm64, the dev box is x86.
- The dev box is **not** throughput-representative of production and its numbers must never be
  quoted as production figures.

### 7.8 Testing

- `tests/unit/` — router resolution, chunker on golden structures, idempotency, failure typing;
  fakes only, no network or DB.
- `tests/contract/` — the ingest and quarantine endpoints against `contracts/openapi/`.
- `tests/integration/` — Testcontainers Postgres+pgvector and object store; real end-to-end ingest.
- **Format fixture corpus** — one fixture per supported type plus a deliberate edge-case set
  (0-byte, encrypted PDF, corrupt header, mixed-language, nested archive, 10k-row sheet, email with
  attachments). Every edge case is a fixture; that is what "covers all edge cases" means here.
- A masking assertion in the ingest path: seeded synthetic identifiers must never reach the store.

## 8. Sequencing and dependencies

Vault, Shield and Cortex ports do not exist yet and belong to other owners. **This work does not
block on them:** we build against `fakes.py` from day one, and draft the ports we need as proposals
for their owners to review through CODEOWNERS. Vault owns the chunk DDL and migrations, so the
chunk/job schema lands as a Vault-reviewed migration, not a Lens one.

Decomposition into ≤400-line PRs, one feature ID each, roughly: contract + job API → type detection
and registry → Docling handler → chunker → contextualizer → mask/embed/store wiring → OCR handler →
catch-all + quarantine → fixtures and edge cases.

## 9. Decisions left to the builder

- Exact library versions, pinned after a per-dependency licence check (ADR 0002). **Note:
  PaddleOCR-VL's weights licence is unverified — counsel must clear it or the OCR slot swaps.**
- Tika vs Unstructured for the catch-all — decide on the real corpus.
- Chunk size/overlap targets — tune against the retrieval golden set once search exists.
- Queue technology. **My call**: a Postgres-backed job queue behind a Vault port, so no new stateful
  service appears and job state stays transactional. Revisit if throughput demands a broker.
- Handler registry shape, archive depth/size bounds, type-sniffing library, retry curves,
  span representation, metric names, fixture layout.
