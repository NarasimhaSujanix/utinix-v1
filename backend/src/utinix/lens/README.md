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

| Script | Languages (of the 23) | Line OCR (PP-OCRv5) | Vision model (PaddleOCR-VL) | Real scans, vision model² |
|---|---|---|---|---|
| Latin | en, and romanised Indic | reads · 0.5 to 0.7 % CER¹ | reads · 0.21 %¹ | 0.9 % |
| Devanagari | hi, mr, ne, sa, kok, brx, doi, mai | not read · ~100 % wrong¹ | reads · 0.07 %¹ | 4 to 11 % |
| Bengali | bn, as | not read | reads | 10 %, 17 % |
| Malayalam | ml | not read | reads | 16 % |
| Perso-Arabic | ur, sd, ks | not read | reads; Kashmiri poor | 10 %, 9 %, 28 % |
| Telugu | te | not read | **poor** | 28 % |
| Tamil | ta | not read | **poor** | 37 % |
| Gurmukhi | pa | not read | **poor** | 40 % |
| Kannada | kn | not read | **poor** | 47 % |
| Oriya | or | not read · ~100 % wrong¹ | **poor** · ~36 %¹ | 51 % |
| Gujarati | gu | not read | **poor** | 78 % |
| Ol Chiki | sat | not read | **not read**³ | 65 % |
| Meetei Mayek | mni | not read | **not read**³ | 97 % |
| digits (every script) | — | reads · ~1 %¹ | reads · 0.00 %¹ | not measured |

**Handwriting** is read by the vision model only: English at 5 % CER on clean lines and 20 % on phone
photos, Hindi at 33 %, other scripts not measured. Print and handwriting on one page are both read;
Chat passes a page line OCR is unsure of to the vision model.

¹ Clean synthetic scans, one page or a few per script:
[ocr-accuracy-synthetic.md](../../../../docs/lens/ocr-accuracy-synthetic.md).
² Human-checked blocks of books, papers and forms, 2026-12-29:
[ocr-accuracy-handwriting-languages.md](../../../../docs/lens/ocr-accuracy-handwriting-languages.md).
A script marked **poor** comes back as text that looks right and is wrong in a quarter or more of its
characters, and the gate cannot tell. An optional second reader takes most of them to between 14 and
38 % (Odia and Santali stay above 50 %): see the same page. `ROUTE_SCRIPTS` still lists it as read, because that map only
decides whether an *empty* reading can be trusted to mean a blank page. All numbers are from one
Windows PC (RTX 5080); not yet run on the Spark (#557).
³ Not in the reader's language list. A deployment configured for one of these scripts refuses
a page that OCR returns nothing for (`ladder.SCRIPT_NOT_READ`), or, when only a few pages are like
that, leaves them out and marks them in the Read Quality report: the page may hold the unreadable
script, so it is never indexed as an empty page. The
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
