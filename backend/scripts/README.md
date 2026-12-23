# backend/scripts

Dev-only tools. Nothing here ships or belongs to the `utinix` package.

## lens_smoke.py

Runs a folder of files through the whole Lens ingestion path with the real sandboxed parsers
and the real Shield masking, and fakes for the store, the audit and the embedder. No database
and no model server.

```
cd backend
uv sync --locked --extra parsers
uv run python scripts/lens_smoke.py <folder> --out narasimha/lens_smoke_out
```

Options: `--raw` (also write unmasked stage dumps), `--limit N`, `--only GLOB` (e.g. `'*.pdf'`).
`summary.csv` is written after every file, so a crash keeps partial results.

Per file, under `--out/<index>_<name>/`: `03_masked.txt`, `04_chunks.txt`, `outcome.txt`, and
with `--raw` `01_extracted.txt` and `02_normalized.txt`. At the top level: `summary.csv` and
`throughput.txt` (rates, p50/p95 per stage, sandbox time and restarts, peak RSS, cold against
warm, and an estimate for 10,000 documents).

**Privacy.** Inputs are real data. Output must never be committed, pushed or shared (the
default `narasimha/` folder is git-ignored). Logs hold counts and codes only.

**Known gap (I-6).** Shield's key-based masking (S4) is not built. Keyed CSV/JSON column values
(for example an `Aadhaar` or `Mobile` column) may appear unmasked in `03_masked.txt` and
`04_chunks.txt` until S4 lands. `--raw` dumps are always unmasked.

**Expected outcomes.** ZIPs and PBIX are typed `unsupported_type` while archives are gated.
Scanned PDFs and legacy-font PDFs are quarantined while OCR is gated. CSV and PPTX should ingest.

**Platform.** The sandbox memory cap works only on Linux, and peak RSS is reported only there
(`n/a` on Windows). Take throughput numbers on Linux and record the machine's load.
