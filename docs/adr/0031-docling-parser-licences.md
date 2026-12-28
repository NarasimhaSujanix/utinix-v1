# 0031. Docling parser stack: licences, pinned weights, one importer

- Status: Proposed (counsel review pending for the three LGPL rows)
- Date: 2026-12-22
- Owner: Lens (Narasimha)
- Reviewers: leads, Bedrock

## Context

Lens routed extraction (KN-06, design spec section 7.6) adds Docling as the first parser for PDF,
DOCX and PPTX. Docling brings torch, two model families (layout and TableFormer) and PDFium.
Utinix is resold and installed on customer premises, so ADR 0002 applies to every piece: no
non-commercial terms, no source-available licences, no GPL or AGPL inside our process, nothing
that phones home. PyMuPDF (`fitz`) is excluded by ADR 0002 and must not enter the tree.

Licences were read on 2026-12-22 from each wheel's metadata (`License-Expression`, `License`,
bundled licence files) after `uv lock`, and from the model cards at the pinned revisions. The
`parsers` extra adds 91 packages; all of them are listed in the PR text. The rows below are the
ones that matter.

| Item | Version / revision | Licence | Verdict |
|---|---|---|---|
| docling, docling-slim | 2.159.1 | MIT | Pass |
| docling-core | 2.110.0 | MIT | Pass |
| docling-ibm-models | 4.0.6 | MIT | Pass |
| docling-parse | 7.29.1 | MIT | Pass |
| pypdfium2 | 5.16.0 | Apache-2.0 or BSD-3-Clause (some docs CC-BY-4.0) | Pass |
| PDFium (inside pypdfium2) | as bundled | BSD-3-Clause; FreeType under the FTL option; ICU, libjpeg-turbo, libpng, zlib, lcms2, OpenJPEG, abseil: permissive. ICU's GPL text covers build macros only | Pass |
| openpyxl (light XLSX parser, imported directly) | 3.1.5 | MIT | Pass |
| python-docx (light DOCX parser, runs before Docling) | 1.2.0 | MIT | Pass |
| python-pptx (light PPTX parser, imported directly) | 1.0.2 | MIT | Pass |
| torch (CPU) | 2.16.0 (+cpu on Linux) | BSD-3-Clause core; Apache-2.0, MIT, ISC, Zlib, BSD-2-Clause and BSL-1.0 parts (BSL-1.0 is Boost, not Business Source) | Pass |
| torchvision | 0.29.2 | BSD-3-Clause | Pass |
| transformers, accelerate, huggingface-hub, safetensors, tokenizers, kernels | 5.27.1, 1.16.0, 2.8.0, 0.8.0, 0.23.3, 0.19.3 | Apache-2.0 | Pass |
| rapidocr (pulled by `docling[standard]`; OCR stays off) | 3.10.1 | Apache-2.0; bundled PP-OCR models Apache-2.0 | Pass, unused |
| opencv-python-headless (pulled by rapidocr) | 5.1.0.95 | Apache-2.0; bundles FFmpeg (LGPL-2.1, unmodified shared libraries) and libgfortran (GCC runtime exception) | Pass, counsel: same class as psycopg (LGPL, unmodified) |
| shapely (pulled by rapidocr) | 2.2.0 | BSD-3-Clause; bundles GEOS (LGPL-2.1) as unmodified shared libraries in `shapely.libs` | Pass, counsel: dynamic linking, same class as psycopg |
| lxml (pulled by doclang, python-docx, python-pptx) | 6.2.1 | BSD-3-Clause; the binary wheels bundle libxml2, libxslt (MIT) and GNU libiconv (LGPL-2.1). libiconv is **statically linked** into `lxml/etree*.so` (its symbols are defined there; checked on the Linux wheel) | Pass, counsel: static linking of LGPL-2.1 is not the psycopg class. LGPL-2.1 section 6 then asks that a recipient can relink against a changed libiconv (object files or source for lxml, which is BSD and public) |
| tqdm | 4.70.2 | MPL-2.0 and MIT (file-level copyleft, unmodified) | Pass |
| easyocr, onnxruntime, pymupdf/fitz | absent | - | Pass |
| Layout weights `docling-project/docling-layout-heron` | `8f39ad3c0b4c58e9c2d2c84a38465abf757272d8` | Apache-2.0 | Pass |
| Layout weights, ONNX export `docling-project/docling-layout-heron-onnx` | `40bde044036bb181c130ddf6c51792187268748f` | Apache-2.0 | Pass |
| TableFormer weights `docling-project/docling-models` | tag v2.3.0, `fc0f2d45e2218ea24bce5045f58a389aed16dc23` | CDLA-Permissive-2.0 | Pass |

We found no telemetry in Docling, docling-parse, docling-ibm-models, pypdfium2 or rapidocr.
Hugging Face Hub telemetry is off whenever `HF_HUB_OFFLINE=1` is set, and the fetch sets
`HF_HUB_DISABLE_TELEMETRY=1`. rapidocr can download OCR models from ModelScope on first use, and
Docling turns OCR on by default, so OCR must be switched off explicitly (see Consequences).

## Decision

Docling ships, in an optional `parsers` extra in `backend/pyproject.toml`, pinned exactly
(`docling==2.159.1`) and locked in `uv.lock`. On Linux, torch and torchvision come from the
PyTorch CPU index (`explicit = true`), so neither the aarch64 Sparks nor x86_64 machines pull
CUDA; on Windows and macOS the PyPI wheels are already CPU-only.

`utinix.lens` is the only layer that imports `docling`, `docling_core`, `pypdfium2` or `torch`.
The import-linter contract `docling-only-lens` enforces this. The API process never loads them:
`utinix.lens.api` reaches Docling only through a function-local import, and the parser runs in
the worker's sandboxed child process (design spec section 7.5).

Weights are never downloaded at runtime. `deploy/lens/docling-weights.sha256` records, for each
repository in the table, its revision commit and a SHA-256 per weight and config file; the weight
hashes match the Hub's LFS records at those commits. `make docling-weights` runs
`hf download <repo> --revision <commit>` for each of them into `$UTINIX_DOCLING_ARTIFACTS`
(default `~/.cache/utinix/docling`), in the `<org>--<name>` folders Docling expects, then runs
`sha256sum --check --strict` and exits non-zero on any mismatch. If the files already verify, the
target does not touch the network. Docling then runs with `artifacts_path` set to that directory
and `HF_HUB_OFFLINE=1`. The weights live outside the repository.

We do not use `docling-tools models download`: in 2.159.1 it fetches the layout repositories at
`main`, so a fresh install would break whenever upstream moves `main`. Changing a pin is a PR that
updates this ADR and the checksum file together.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep only pypdf and python-docx | No layout model: no reliable headings, tables or reading order, which clause splitting needs |
| `docling-slim` with only the PDF, layout and table extras | Drops rapidocr, OpenCV (bundled FFmpeg) and shapely (GEOS), but the slim extras are newer and less exercised; revisit when OCR lands |
| docling-serve as a separate container | Strongest isolation, but P0 has no images (ADR 0003); design spec section 6, option C |
| Let Docling download weights on first use | Breaks offline installs and the "nothing phones home" rule |
| Marker / Surya, MinerU, PyMuPDF | Excluded by ADR 0002 (licences) |

## Switch trigger

Any of: a Docling upgrade that changes a licence in the table; a new weight or package that fails
ADR 0002; counsel rules against LGPL libraries inside the process (shared, or lxml's static
libiconv); or the Hub's pinned files change (the checksum check fails).

## Consequences

- CI installs the extra and fetches the weights (cached on the checksum file's hash). The backend
  job's time is measured on the first PR run; if it breaks its 20-minute limit, the parser tests
  move to a new required job in a `repo` PR for a lead.
- The `parsers` pytest marker labels tests that need the extra and the weights.
- The Docling converter (Task 9b) must set `do_ocr=False` explicitly: Docling enables OCR by
  default, and rapidocr could then fetch models from ModelScope at runtime.
- A plain `uv sync` without the extra still works; Docling code paths then stay behind the
  `UTINIX_LENS_DOCLING` flag (default off).
- The venv grows by about 1.3 GiB on Linux (torch CPU, OpenCV, transformers), plus about
  670 MiB of weights in `$UTINIX_DOCLING_ARTIFACTS`.
  A budget-sheet entry is still required before Docling runs on Spark A.
