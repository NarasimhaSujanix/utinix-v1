# OCR VLM evaluation lab (lens/ocr_lab)

Local vLLM-based OCR bake-off for the Utinix document pipeline. Two models, both Apache-2.0,
both served with vLLM, tested on sample PDFs from this repo.

> Spike / research only. Weights live under `models/` (multi-GB, **not** meant for git commit —
> ask a human owner before committing weights; AGENTS.md forbids committing weights/large blobs).

## Machine

- GPU: NVIDIA RTX 5080, 16 GB, compute capability 12.0 (Blackwell / sm_120), driver 616.92
- Runtime: Docker Desktop (Linux containers) with the `nvidia` container runtime. GPU confirmed
  reachable inside a CUDA 12.8 container. vLLM does **not** run natively on Windows, so everything
  runs in containers.
- Host Python is 3.14 (too new for torch/vLLM) — only used via `uv` for downloading weights.

## Models under test

| # | Model | Repo | Size | Serving model |
|---|-------|------|------|---------------|
| 1 | PaddleOCR-VL-1.8 | `PaddlePaddle/PaddleOCR-VL-1.8` | ~0.9B | vLLM OpenAI server + `paddleocr` pipeline client |
| 2 | MinerU2.5-Pro | `opendatalab/MinerU2.5-Pro-2605-1.2B` | ~1.2B | vLLM **in-process engine** via `mineru` client |

Both licensed **Apache-2.0**.

## How each model is served (from the official model cards)

### PaddleOCR-VL-1.8 — vLLM HTTP server + pipeline client
The VLM is served over an OpenAI-compatible `/v1` endpoint. The *document parse* (layout
detection, reading order, tables, formulas) is produced by the `paddleocr` pipeline, which calls
the server per detected region. PDFs are ingested by the pipeline client.

Server (official flags; vLLM 0.19.0 in PaddlePaddle's image):
```
vllm serve /model \
  --served-model-name PaddleOCR-VL-1.8-0.9B \
  --trust-remote-code \
  --max-num-batched-tokens 16384 \
  --no-enable-prefix-caching \
  --mm-processor-cache-gb 0 \
  --host 0.0.0.0 --port 8000
```
Client points at it with: `--vl_rec_backend vllm-server --vl_rec_server_url http://<host>:<port>/v1`

Task instruction strings the VLM understands (Transformers path): `OCR:`, `Table Recognition:`,
`Formula Recognition:`, `Chart Recognition:`, `Spotting:`, `Seal Recognition:`.

### MinerU2.5-Pro — vLLM in-process engine via mineru client
No standalone OCR `vllm serve` endpoint is documented. Recommended path:
```
pip install "mineru-vl-utils[vllm]"   # + mineru
# in Python:
from mineru_vl_utils import MinerUClient, MinerULogitsProcessor  # logits proc if vllm>=0.10.1
# build vllm LLM(...) with logits_processors=[MinerULogitsProcessor], then:
client = MinerUClient(backend="vllm-engine", vllm_llm=llm)
content_list = client.two_step_extract(Image.open("page.png"))
```
Requires vllm>=0.10.1, transformers>=4.56.0.

## Test inputs

Sample PDFs already in the repo (used as the "random PDFs"):
- `docs/plans/01-production-plan.pdf`, `02-layer-tool-options.pdf`, `03-utility-implementation-plan.pdf`
- `narasimha/reports/reports/Utinix flow maps.pdf` (diagram-heavy — good layout/reading-order test)

## Layout

```
ocr_lab/
  models/     downloaded weights (PaddleOCR-VL-1.8/, MinerU2.5-Pro-2605-1.2B/)
  tests/      rendered page images + model outputs (markdown/json) + timings
  logs/       download + server + pull logs
  README.md   this file
```

## Gotcha found during setup (important)

Stock `vllm/vllm-openai:latest` **does not serve PaddleOCR-VL-1.8**. vLLM resolves the
architecture, but its PaddleOCRVL code expects `config.text_config` while the HF 1.8 config keeps
text params flat → `AttributeError: 'PaddleOCRVLConfig' object has no attribute 'text_config'`
(version/transformers mismatch; model saved with transformers 4.55.4).

The working path is PaddlePaddle's **pinned vLLM 0.19.0 image** + the **`_infer` checkpoint**
(from BOS, not the HF safetensors), driven by the **pipeline image** (PP-DocLayoutV4 layout +
reading order). Scripts: `serve_paddleocr.ps1` (server) and `run_paddleocr_pdf.ps1` (client).

- `serve_paddleocr.ps1` → `.../paddleocr-genai-vllm-server:...vllm0.19.0` serving `models/PaddleOCR-VL-1.8_infer` on :8118
- `run_paddleocr_pdf.ps1` → `.../paddleocr-vl:paddleocr3.8-nvidia-gpu` runs `paddleocr doc_parser` against it
- The HF safetensors (`models/PaddleOCR-VL-1.8/`) are still useful for the Transformers element-level path.

## Status

- [x] GPU reachable in Docker (sm_120)
- [x] HF weights downloaded (PaddleOCR-VL-1.8 1.80 GB; MinerU2.5-Pro 2.17 GB)
- [x] Stock vLLM image pulled — rejected for PaddleOCR (wrong version)
- [x] Official PaddleOCR vLLM 0.19 image (32.8 GB) + pipeline image (13.3 GB) pulled, infer checkpoint fetched
- [x] **PaddleOCR-VL-1.8 served + tested on PDFs — WORKING** (64-page plan PDF, ~30 s ≈ ~2 pages/s; md+docx+json+tables)
- [x] **MinerU2.5-Pro tested on PDFs — WORKING** (same 64-page PDF, 137.5 s = 0.47 pages/s, markdown)
- [x] Quality + throughput notes recorded (see below)

## Final comparison (same 64-page PDF, RTX 5080 16 GB, 2026-12-15)

| | PaddleOCR-VL-1.8 | MinerU2.5-Pro-2605 |
|---|---|---|
| Serving | vLLM 0.19 HTTP server + pipeline (official images) | in-process vLLM engine (custom image `mineru-runner:local`) |
| Throughput (measured) | ~2 pages/s | 0.47 pages/s |
| Layout stage | PP-DocLayoutV4 **on CPU** (Paddle engine rejects sm_120) | handled inside the VLM |
| GPU use | VLM on GPU, layout on CPU | all on GPU |
| Outputs | md + docx + json + layout PNG + tables (HTML/XLSX) | md only (our runner) |
| Table quality | faithful, clean | faithful, minor stray spaces in some tokens |
| Weights for vLLM | `_infer` checkpoint (not HF safetensors) | HF safetensors work directly |
| max context | 16384 | **8192** (model cap) |

**The throughput numbers are NOT apples-to-apples** and must not be read as "PaddleOCR is 4x faster":
- PaddleOCR's pipeline is natively async/batched; MinerU here ran **one page at a time** (our simple
  runner, no batching/concurrency) — MinerU would be substantially faster with concurrent requests.
- PaddleOCR ran layout on CPU (a handicap), yet still led — because the pipeline overlaps stages.
- For a fair throughput verdict, re-run MinerU with batched/concurrent extraction.

**Takeaway:** both produce high-quality parses of these documents. PaddleOCR-VL-1.8 is the more
complete, faster, richer-output option out of the box here; MinerU is viable but needs batching
tuning and only emits markdown via this runner. Neither was tested on Indic-script pages yet — do
that next with real utility documents (bills/Aadhaar/regional-language) before choosing.

### Result — PaddleOCR-VL-1.8 (verified 2026-12-15)

- Server: official vLLM-0.19 image, infer checkpoint, `localhost:8118/v1`, ready in ~110 s.
- Client: pipeline image, `paddleocr doc_parser`, **layout stage forced to CPU** (`--device cpu`)
  because this image's PaddlePaddle build rejects Blackwell sm_120 (`Unsupported GPU architecture`);
  VLM recognition stays on the GPU via the server. Keep `--gpus all` so `libcuda.so.1` is present.
- 64-page `03-utility-implementation-plan.pdf` → ~30 s processing (~2 pages/s on RTX 5080, layout on CPU).
- Output quality high: complex 5-col tables transcribed faithfully (incl. `sm_121`, CLI flags, escaped chars).
- Outputs in `tests/output/impl-plan/`: per-page `.md`, `.docx`, `_res.json`, `_layout_det_res.png`, `*_table_*.html/.xlsx`.
