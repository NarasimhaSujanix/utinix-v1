# 0038. Retrieval upgrades land through the recall harness

- Status: Proposed
- Date: 2026-12-29
- Owner: Vault (Indra) + Lens (Narasimha)
- Reviewers: leads, Shield + Proof (Kartick), Weave (Madhan)

## Context

`retrieval.search_chunks()` is hybrid: FTS (`plainto_tsquery('simple', q)` + `ts_rank_cd` on
`content_tsv`) and dense (pgvector cosine on 1024-dim bge-m3), fused by Reciprocal Rank Fusion
with k = 60. Several plausible upgrades are on the table: a BM25 extension in place of FTS, a
cross-encoder reranker over the fused top-k, a different embedder (Qwen3-Embedding-4B,
jina-embeddings-v4), a different fusion. Each looks right in isolation. Each has footguns on
this corpus that published benchmarks do not predict: three Indic languages, tenancy filters in
the retrieval SQL, a breadcrumb-aware chunker (#564).

The recall harness already exists. `backend/scripts/retrieval_recall.py` ingests the synthetic
corpus into a throwaway Postgres (Testcontainers), runs the real search and rerank code as the
chat lane does, and reports recall@1, recall@5 and recall@20 per language and per format, plus
a control run with shifted questions and a permission-leak count. The numbers from its latest
run are in the next section; the source is [docs/lens/retrieval-recall.md](../lens/retrieval-recall.md).

Forces:

- Retrieval quality is a number, not a pass/fail. A hybrid search that regresses 20% on Hindi
  can still pass every correctness test.
- Published benchmarks for BM25 extensions and newer embedders are over different corpuses
  (MTEB, MIRACL subsets) and different chunking. On this corpus, every past retrieval change
  has moved numbers in ways no paper predicted (breadcrumb-aware chunks, the OCR fallback).
- The full 300-case golden set, the judge and a CI recall gate belong to issue #133. Until then
  the harness is a developer run, not a gate.

## Baseline reference run

Measured 2026-12-28 by Narasimha on a Windows PC with an RTX 5080 (not on Spark); 117
answerable cases over 41 synthetic documents, embeddings from bge-m3, rerank by
bge-reranker-v2-m3. Full report: [docs/lens/retrieval-recall.md](../lens/retrieval-recall.md).

| Format | Passages | recall@1 | recall@5 | recall@20 | After rerank (6) |
|---|---|---|---|---|---|
| Markdown | 286 | 0.806 | 0.973 | **1.000** | 0.984 |
| DOCX | 331 | 0.772 | 0.956 | **0.996** | 0.954 |
| Text PDF | 608 | 0.530 | 0.819 | **0.895** | 0.785 |
| Text PDF, broken Hindi pages read by OCR | 608 | 0.556 | 0.862 | **0.938** | 0.828 |
| Scanned PDF, read by OCR | 616 | 0.556 | 0.871 | **0.946** | 0.828 |
| Markdown, with 2,475 unrelated passages | 2,761 | 0.755 | 0.964 | **1.000** | 0.981 |
| Text PDF, with 2,475 unrelated passages | 3,083 | 0.504 | 0.811 | **0.895** | 0.789 |

By language, recall@20 on the Text PDF runs:

| Language | Cases | Text PDF | Text PDF, Hindi via OCR |
|---|---|---|---|
| English | 101 | 0.962 | 0.962 |
| Hindi | 8 | 0.250 | 0.875 |
| Hindi-English | 4 | 0.875 | 0.875 |
| Odia | 3 | 0.333 | 0.333 |
| Bengali | 1 | 1.000 | 1.000 |

- **P0 gate (recall@20 ≥ 0.90):** met for Markdown, DOCX, clean scans, and Text PDF with
  the OCR fallback. Missed by Text PDF without the fallback (Hindi pages stored damaged)
  and by Odia PDFs (same damage, no fallback yet).
- **Control.** Each case scored on another case's question: recall@20 between 0.02 and
  0.11 across the seven runs, so the score depends on the question.
- **Permission leaks.** Zero across all 122 cases; 5 cases directly ask for a barred
  document and it stays hidden; 12 are version traps.
- **Known gaps the baseline names.** (a) The reranker drops 16 right answers in the
  text-PDF run; they are found by search but not in the 6 passages the model sees.
  (b) Odia text PDFs are stored damaged like Hindi, with no OCR fallback yet.
- **Limits of this baseline.** Questions were drafted by an AI from the same documents
  scored, and 22 reuse the clause's own wording; a second AI review corrected 41 cases
  before the run, but no subject expert has signed off. The corpus is small (fewer than
  200 passages an asker can see on the Markdown run). Real production questions will be
  harder. The run is on one GPU, not Spark; the "6 after rerank" column moves by about
  ±0.004 between runs of the same files.

A proposed upgrade cites the same rows for the proposed state. A change that cannot beat
the baseline on the formats and languages it already passes is a regression.

## Decision

A change that could move retrieval recall lands only with before/after numbers from the recall
harness, under the same conditions, committed in the pull request. "Could move recall" covers:
the embedder, a reranker, the lexical index or scorer, the fusion formula, the chunker's
boundaries, and any filter that alters what `retrieval.search_chunks()` returns.

- **How to run it.** `make eval-retrieval`. It needs Docker and the two Forge models of
  `deploy/cortex/catalogue.yaml` (start them with `make forge-up`). Extra arguments go through
  `ARGS=...`: `--out <dir>`, `--documents <dir>`, `--distractors <dir>`. The script prints the
  result next to the P0 target and always exits 0.
- **What the PR records.** A dated section appended to `docs/lens/retrieval-recall.md` with the
  proposed state next to the baseline: the per-format and per-language recall@1/@5/@20 table,
  the "6 after rerank" column, the control number, and the permission-leak count. One command
  (`make eval-retrieval ARGS="--out ..."`) writes `summary.md` and `cases.csv` for the run; the
  summary paragraph is what the PR pastes.
- **What passes.** The P0 gate (`gates.yaml` `phases.P0.recall_at_20` = 0.90) must be met on
  every language and format that already met it in the baseline. A language with fewer than 5
  cases (Bengali, Odia today) is reported, not gated, until the golden set grows. The control
  (each case scored on another case's question) must stay below 0.20: a proposed change that
  raises the control is leaking the question into retrieval, not improving it. Permission leaks
  must stay at zero (I-5).
- **A swap diagnoses first.** The baseline names the two open gaps: the reranker drops 16
  right answers on text PDFs, and Odia PDFs are damaged. A proposed change states which case
  group it moves. "Benchmark X scores higher" is not a diagnosis.
- **Scope.** The ADR covers what `search_chunks` returns and how the top-k is reranked. Changes
  only to how results are consumed (the chat state machine, the citation panel, the answer
  model) have their own evals and are out of scope here.

## Alternatives considered

| Option | Why not |
|---|---|
| Adopt the upgrade whose paper benchmarks look strongest; measure after it lands | The paper corpuses are not this one. Every retrieval change here so far (breadcrumb chunks #564, OCR fallback) moved numbers the paper did not predict. A regression that ships is harder to roll back than one that never lands. |
| Correctness-only integration tests ("search returns something that matches") | They say pass/fail. Recall is a number. A hybrid that regresses on 20% of Hindi questions passes these and reaches users. |
| Make the harness optional until #133 | The baseline already exists. Treating it as absent for a swap is the whole problem this ADR removes. The 20-minute dev-run cost is author time, not CI time. |
| Record before/after in the PR body only | PR bodies are not searchable after merge. `docs/lens/retrieval-recall.md` already carries the baseline; every run joining it is the trail. |

## Switch trigger

Revisit when the golden set reaches 300 cases (issue #133). At that size the harness becomes a
CI gate rather than a dev run, and "the PR appends a dated section" becomes "CI records the
run and the PR cites it". Revisit also if a retrieval PR lands without a harness run and the
next release's correctness numbers drop: the discipline failed and needs enforcement, not
exhortation.

## Consequences

- A retrieval PR costs one or two harness runs (~20 minutes each on a laptop GPU, longer on
  Spark). Author time, not CI time. The same run doubles as rollout evidence.
- The three upgrades named in the hybrid-search review come with a harness run before an ADR,
  not after: pg_search BM25 in place of `ts_rank_cd`, a cross-encoder reranker (bge-reranker-v2
  or newer), Qwen3-Embedding-4B at Matryoshka dim 1024.
- A reranker swap counts as retrieval, because it changes the six passages the model sees.
  Tuning rerank top-n or the RRF k also counts.
- `docs/lens/retrieval-recall.md` accumulates history. When it grows past one screen it moves
  to one file per run under `docs/lens/retrieval-recall/`, with the top file as an index. Not
  yet.
- The ADR does not create a CI gate; it formalises a review expectation. The PR template picks
  up a "recall harness run" checkbox at the same time, so a reviewer can refuse a retrieval PR
  that does not cite one.
