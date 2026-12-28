# backend/scripts

Dev-only tools. Nothing here ships or belongs to the `utinix` package.

## lens_smoke.py

Runs a folder of files through the whole Lens ingestion path with the real sandboxed parsers
and the real Shield masking, and fakes for the store, the audit and the embedder. No database
and no model server.

```
cd backend
uv sync --locked --extra parsers
uv run python scripts/lens_smoke.py <folder> [--out DIR]
```

The folder is searched recursively (hidden files and symlinks are skipped). The default output is
`<repo root>/narasimha/lens_smoke_out`, an absolute path that git ignores. An `--out` inside the
repo but outside `<repo root>/narasimha/` is refused (exit code 2); a path outside the repo is fine.

Each file is one `ingest_object` call watched by Lens's optional `StageObserver`, so the output
files and the outcome always agree. A file that crashes the harness is recorded as
`harness_error` (exception class only) and the run goes on.

Options: `--raw` (also write unmasked stage dumps), `--limit N` (N >= 1), `--only GLOB` (e.g. `'*.pdf'`).
`summary.csv` is written after every file, so a crash keeps partial results.

Per file, under `--out/<index>_<name>/`: `03_masked.txt`, `04_chunks.txt`, `outcome.txt`, and
with `--raw` `01_extracted.txt` and `02_normalized.txt`. At the top level: `summary.csv` and
`throughput.txt` (rates, p50/p95 per stage, sandbox time and restarts, peak RSS, cold against
warm, and an estimate for 10,000 documents).

**Privacy.** Inputs are real data. Output must never be committed, pushed or shared (the
default folder is git-ignored). Logs hold counts and codes only.

**Known gap (I-6).** Shield's key-based masking (S4) is not built. Keyed CSV/JSON column values
(for example an `Aadhaar` or `Mobile` column) may appear unmasked in `03_masked.txt` and
`04_chunks.txt` until S4 lands. `--raw` dumps are always unmasked.

**Expected outcomes.** ZIPs and PBIX are typed `unsupported_type` while archives are gated.
Scanned PDFs and legacy-font PDFs are quarantined while OCR is gated. CSV and PPTX should ingest.

**Platform.** The sandbox memory cap works only on Linux, and peak RSS is reported only there
(`n/a` on Windows). Take throughput numbers on Linux and record the machine's load.

## lens_ocr_replay.py

Replays saved PaddleOCR-VL page results (`*_res.json`) through what the pipeline runs after an
OCR reader answers: the reply parser, DocIR, the quality gate and the conversion to pipeline
blocks. No model server, no network.

```
cd backend
uv run python scripts/lens_ocr_replay.py <folder> [--lite DIR] [--hints hi,en] [--out DIR]
```

It prints counts, block kinds and gate reasons only, and exits 1 if the gate would refuse any
page. `--lite DIR` adds the digit cross-check against line-OCR results with the same file names.
`--out` writes DocIR, which holds the pages' UNMASKED text: inside the repo it is refused unless
it is under `<repo root>/narasimha/`.

## retrieval_recall.py

Measures recall@20 of the golden retrieval cases (`evals/golden/*/retrieval.jsonl`) through the real
ingestion, search and rerank code. It needs Docker (a throwaway Postgres) and the two Forge models
of `deploy/cortex/catalogue.yaml`.

```
cd backend
export UTINIX_CORTEX_URL_EMBED=http://127.0.0.1:18001
export UTINIX_CORTEX_URL_RERANK=http://127.0.0.1:18002
uv run python scripts/retrieval_recall.py [--documents DIR] [--distractors DIR] [--out DIR]
```

- `--documents DIR`: the synthetic corpus as files named `<document>@<version>.<ext>`, to measure a
  format. Without it every document is ingested as Markdown.
- `--distractors DIR`: unrelated files to add to the index. They are counted, never named or quoted.
- To read scans or broken Hindi pages, also set `UTINIX_LENS_OCR=on` and `UTINIX_OCR_URL`.
- `--out DIR`: writes `summary.md` and `cases.csv`.

It prints the result next to the P0 target but always exits 0 on a miss: it is a measurement, not a
CI gate. Latest results: [docs/lens/retrieval-recall.md](../../docs/lens/retrieval-recall.md).
