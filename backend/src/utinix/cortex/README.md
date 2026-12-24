# Cortex + Forge (`backend/src/utinix/cortex`, `deploy/cortex`)

Owner: **Lourdu Raju** · Team: `@SujanixPvtLtd/cortex-forge`

**Cortex** is the model catalogue and the only HTTP client to model servers. **Forge** is the vLLM
serving: this phase, three local vLLM 0.33.0 processes on Spark A (ADR 0003, ADR 0016). Everyone
else calls stable aliases; swapping a model is a Cortex change plus a Proof run, and no caller
changes. Only this team runs the model servers.

## Where you work

- `cortex/` aliases, client, `ports.py`/`fakes.py`, budget check, manifest renderer, bench;
  `deploy/cortex/` catalogue (with the memory budget) and `run-local.sh`. See
  [deploy/cortex/README.md](../../../../deploy/cortex/README.md) for commands and fixes.
- The `httpx-only-cortex-relay` wall in `backend/pyproject.toml` already enforces that only
  `cortex` and `relay` import `httpx`.

## Ports you offer

`ChatModelPort` (`stream`, `complete`), `EmbedderPort`, `RerankerPort` in `ports.py`, each with a
fake in `fakes.py`.

| Alias | P0 model | Used by |
|---|---|---|
| `reason` | nvidia/Qwen3.6-35B-A3B-NVFP4 at `--gpu-memory-utilization 0.29`, `kv_cache_gib` 10.5 (~31 GiB in use), thinking off | Weave |
| `draft` | same server, thinking on: `thinking_budget` 2048 inside `max_tokens` 8192 (up to ~6k visible) | Weave (letters, tables, files) |
| `swift` | same server, thinking off, 256 tokens | Weave (lane), Lens (context lines) |
| `embed` | BAAI/bge-m3, dense vectors only, vLLM pooling | Lens, Vault |
| `rerank` | Qwen/Qwen3-Reranker-0.6B at 0.03, vLLM `/rerank` | Lens |

`OcrReaderPort` (`ocr.py`, `HttpOcrReader`) reads one page picture with `ocr` (PaddleOCR-VL) or
`ocr_lite` (PP-OCRv5) through the OCR service of [deploy/lens](../../../../deploy/lens/README.md).
These two are not in the catalogue: the service does not speak vLLM's API, and the models have no
budget-sheet entry yet, so the worker's flag `UTINIX_LENS_OCR` is off by default.

There is no `guard` or `judge` alias. Shield has only a memory reservation (0.095) in the
catalogue; guard models are not served yet. The Proof judge is chosen in ADR 0009.

## P0 scope

- vLLM 0.33.0 from the pinned environment at `VLLM_VENV` (default `~/llm-prod/serving/.venv`);
  xgrammar structured output. Pinned by image digest when k3s arrives (later).
- Memory budget for one Spark: sum of vLLM fractions ≤ 0.65; ≥30 GiB free at peak;
  `make forge-check` rejects violations (CI runs it)
- Readiness: `run-local.sh` starts servers one at a time and waits for `/health`
- vLLM caps reason/draft/swift together at 32 concurrent generations (`max_num_seqs`) and queues
  the rest: callers see a slower first word or `ModelTimeout`; `ModelOverloaded` only when vLLM
  returns 429/503
- **AD-MD-01** Model register data: model, licence, revision, memory fraction, eval scores

## P0 build order (WS3)

| Day | Build |
|---|---|
| 1 | Catalogue + budget check; `run-local.sh`; reason at 0.29 with explicit KV size; smoke test; tok/s baseline (done, ADR 0004) |
| 1 | `embed` and `rerank` on vLLM pooling (done, ADR 0016) |
| 4 | xgrammar quote-then-answer schema with Madhan |
| 5 | Guard models with Kartick (shadow/log-only), inside Shield's 0.095 reservation |
| 7 | Load probe at 8/16/32 streams; record TTFT (32 concurrent answers measured OK) |
| 8–10 | Model register rows; capacity note; k3s packaging when ADR 0003's switch trigger fires |

## Done for P0

TTFT p50 < 3 s and p95 < 10 s at 10 concurrent; MemAvailable ≥ 30 GiB at load-test peak; every model
revision-pinned and recorded with its licence. Measured so far (ADR 0004): embed 8 ms, rerank of 20
passages 24 ms, first token ~80 ms, ~82 tok/s, 32 concurrent answers OK.

## First tasks

Done: ADR 0004 (reason model and memory budget), ADR 0016 (vLLM for all servers), `ports.py` +
`fakes.py`.

1. systemd units for the servers if k3s is more than a week away (ADR 0003: no supervision today).
2. Record the exact package list of `VLLM_VENV` before the next upgrade (ADR 0016).
3. Decide the fate of the old Verity Compose stack still running on Spark A before k3s goes on it (with Bedrock).
