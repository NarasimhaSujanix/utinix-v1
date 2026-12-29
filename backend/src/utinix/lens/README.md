# Lens (`backend/src/utinix/lens`)

Owner: **Narashimha** · Team: `@SujanixPvtLtd/lens`

Turns PDFs and Word files into citable clauses, and turns 150 retrieval candidates into the ≤4k-token
context the model sees. Parsing quality caps retrieval quality, so Lens is measured by recall@20.

## Two lanes, one pipeline

Chat and Knowledge run the same stages; a job's `profile` only chooses settings
(`internal/profiles.py`). The intake gate (`internal/intake.py`, OWASP file upload rules) runs
before any parser, and pages with no text layer go through the OCR ladder (`internal/ladder.py`)
when the worker's `UTINIX_LENS_OCR` flag is on ([deploy/lens](../../../../deploy/lens/README.md)).
A chat attachment is read with one call, `lens.api.read_attachment`. What is built, what is not and who each gap waits on:
[docs/lens/two-lane-ingestion.md](../../../../docs/lens/two-lane-ingestion.md).

## OCR language and script coverage (ADR 0034)

Lens declares the 22 Eighth-Schedule languages and English — 23 codes, in
`internal/ocr_quality.py` (`KNOWN_LANGUAGES`); a deployment names its own with
`UTINIX_OCR_LANGUAGES`. The table below records which OCR engine reads which **script**: line
OCR (PP-OCRv5, the Chat lane's first reader) and the vision model (PaddleOCR-VL, Knowledge's
first reader). `ocr_quality.ROUTE_SCRIPTS` is the machine-readable form of this table; a change
to one must change the other, and `tests/unit/lens/test_language_coverage.py` enforces the codes.

| Script | Languages (of the 23) | Line OCR (PP-OCRv5) | Vision model (PaddleOCR-VL) | Basis |
|---|---|---|---|---|
| Latin | en, and romanised Indic | reads · 0.66 % CER | reads · 0.21 % CER | measured¹ |
| Devanagari | hi, mr, ne, sa, kok, brx, doi, mai | not read · ~100 % wrong | reads · 0.07 % CER | measured¹ |
| Bengali | bn, as | not read | reads | listed² |
| Gurmukhi | pa | not read | reads | listed² |
| Gujarati | gu | not read | reads | listed² |
| Oriya | or | not read · ~100 % wrong | **poor · ~36 % CER** | measured¹ |
| Tamil | ta | not read | reads | listed² |
| Telugu | te | not read | reads | listed² |
| Kannada | kn | not read | reads | listed² |
| Malayalam | ml | not read | reads | listed² |
| Perso-Arabic | ur, ks, sd | not read | reads | listed² |
| Ol Chiki | sat | not read | **not read** | no engine³ |
| Meetei Mayek | mni | not read | **not read** | no engine³ |
| digits (every script) | — | reads · ~1 % | reads · 0.00 % | measured¹ |

¹ [docs/lens/ocr-accuracy-synthetic.md](../../../../docs/lens/ocr-accuracy-synthetic.md): one
Windows PC (RTX 5080), 2026-12-24/25, one page per script, synthetic scans. Not yet re-run on
the Spark (#557). Line OCR reads Latin and digits only; it gets every Devanagari and Odia
character wrong, so broken Devanagari pages go to the vision model alone.
² In PaddleOCR-VL 1.8's documented language list, so the model reads the script, but Lens has
**not measured** it on a native-correct page: a verified answer key per script does not exist
yet (ADR 0034 keeps fallback languages until native-speaker corpora are ready). Fill these cells
by running the accuracy harness once a per-script key exists.
³ Not in either reader's language list. A deployment configured for one of these scripts refuses
a page that OCR returns nothing for (`ladder.SCRIPT_NOT_READ`, `low_quality`, with the page
number): the page may hold the unreadable script, so it is never indexed as an empty page. The
remaining risk is a non-Latin page the line reader writes as Latin gibberish, which the script
check cannot catch (Latin is always accepted); the vision model is the reader for every Indic
script for that reason.

## Where you work

- `lens/`: parser adapters, clause tree, breadcrumbs, contextual chunk headers, reranking, packing.
- Never: SQL (hand chunks to Vault through its port), model URLs (rerank and context lines go through Cortex).

## Ports

| Direction | Port | Counterpart |
|---|---|---|
| consumes | raw documents from the ingestion job contract | Relay (Joel, Ajith) |
| consumes | `RerankerPort`, `ChatModelPort` alias `swift` for context lines | Cortex (Lourdu Raju) |
| offers | `parse(document) -> ClauseTree` with effective dates and breadcrumbs | ingestion worker |
| offers | `rerank_and_pack(query, candidates, budget=4000)` | Weave (Madhan) |
| writes via | Vault repository `upsert_chunks(...)` with audience and validity | Vault (Indra) |

## P0 scope

- **KN-06** Ingestion (L, with Relay); **AD-KN-13** First-read pipeline (L)
- Docling parse → clause tree; tables kept whole or split by row groups with the header repeated
- Clause numbers and **effective-date** extraction; version metadata from the system of record, not the text
- Deterministic breadcrumb (`title › section › clause › effective date`) + 50–100-token LLM context line
- Rerank 150 → 20 with Qwen3-Reranker-0.6B; pack ≤4k tokens; superseded text never passed (supersession)
- Index-time injection scan hook (Shield)

## P0 build order (WS2 with Vault)

| Day | Build |
|---|---|
| 1 | Corpus intake: 2 collections, ~40 docs; version metadata sheet |
| 2 | Docling parse + chunker; clause and effective-date extraction |
| 3 | Contextual chunk headers; bge-m3 dense embedding (via Cortex; it serves dense vectors only, so sparse vectors would need Lens-side work) |
| 5 | Rerank 150 → 20; 4k pack; recall@20 on the first 100 questions |
| 8–10 | Tune on golden set (300); error analysis; final gate run |

## Done for P0

recall@20 ≥ 90% on the golden set; tables intact in the EX-01 circular; every chunk carries clause id,
breadcrumb and validity; parser runs sandboxed with size and time limits (Docling has 43 advisories in 2026).

## First tasks

1. ADR 0005 with Indra: bge-m3 vs Qwen3-Embedding — measurement plan before production ingest.
2. Spec the `ClauseTree` type and the ingestion job contract with Joel/Ajith (Relay).
3. Parser bake-off plan on the pilot corpus: clause-heading accuracy and table fidelity, not leaderboards.
