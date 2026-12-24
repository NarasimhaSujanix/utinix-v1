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
