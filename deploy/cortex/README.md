# Forge: model servers on the Spark

Owner: Cortex + Forge (Lourdu Raju). Code: `backend/src/utinix/cortex/`.

`catalogue.yaml` is the single source of truth. Cortex reads it for aliases and deadlines;
`run-local.sh` starts the servers with args rendered from it; the budget gate checks it. Nothing
else names a model.

This phase (P0, local), all three servers run vLLM 0.33.0 as local processes on Spark A
([ADR 0003](../../docs/adr/0003-local-processes-before-k3s.md),
[ADR 0016](../../docs/adr/0016-vllm-for-all-servers.md)): reason on 127.0.0.1:18000, embed on
18001, rerank on 18002. They need a pinned vLLM Python environment at `VLLM_VENV` (default
`~/llm-prod/serving/.venv`) and the pinned weights in `HF_HOME`. k3s manifests are rendered and
tested but not deployed until the k3s move. Measurements are in
[ADR 0004](../../docs/adr/0004-reason-model-and-memory-budget.md).

| Alias | Server | Model (pinned revision in the catalogue) | Use |
|---|---|---|---|
| `reason` | reason | Qwen3.6-35B-A3B NVFP4, thinking off | grounded answers, first word fast |
| `draft` | reason | same, thinking on: 2048-token thinking budget inside 8192 max tokens (up to ~6k visible) | letters, tables, files (JSON shape, code renders) |
| `swift` | reason | same, thinking off, 256 output | classify, rewrite |
| `embed` | embed | BAAI/bge-m3 (vLLM pooling), dense vectors only | query and passage vectors |
| `rerank` | rerank | Qwen3-Reranker-0.6B (vLLM pooling, yes/no scorer, `/rerank` endpoint) | top passages |

## Commands

```bash
make forge-check                     # catalogue valid + memory budget holds (CI runs this)
make forge-up                        # start every server, one at a time, on 127.0.0.1:18000-18002
eval "$(deploy/cortex/run-local.sh env)" && make forge-smoke   # every alias + latency numbers
make forge-down                      # stop all servers and wait until their memory is freed
make forge-render > forge.yaml       # k3s manifests for later; not deployed this phase
```

Server logs: `$XDG_RUNTIME_DIR/utinix-forge/<server>.log`. To start or restart one server:
`deploy/cortex/run-local.sh start <server>`.

## Rules the code enforces

- Sum of vLLM fractions on the box (ours and Shield's) at most 0.65; worst-case free memory at
  least 30 GiB. `forge-check` fails otherwise, and rendering refuses.
- Revisions are full commit hashes. Servers run offline (`HF_HUB_OFFLINE=1`), no egress, no usage
  stats, no request logging.
- `run-local.sh` refuses to start a server if free memory would drop below the floor, and starts
  servers one at a time (vLLM profiles free memory at load).
- This phase, servers bind to 127.0.0.1 only, so only processes on Spark A can connect. Later, on
  k3s: one replica, `Recreate`, requests == limits, `forge-critical` priority, and only pods
  labelled `utinix.io/cortex-client=true` in `utinix` and `utinix-staging` can connect.
- The client never retries generation, maps 429/503 to `ModelOverloaded`, drops hidden
  reasoning, and records numbers only (I-1).

## Changing a model

1. Download the new weights pinned by revision into `HF_HOME`.
2. Edit `catalogue.yaml`; `make forge-check`.
3. `make forge-down`, then `make forge-up` (or `run-local.sh start <server>`), and `make forge-smoke`;
   note p50/p95 and tok/s.
4. Proof gate run on Spark A this phase (on staging once Spark B is in use).

## Candidates (evaluation only)

Small models we are trying as a fast lane for `swift` and a standby for `reason`. They are in
`catalogue.yaml` with `candidate: true`: no alias can use them, `forge-up` and the manifests
skip them, and they sit outside the production budget. `run-local.sh` starts one only by name
and only if the box stays above the 30 GiB floor.

```bash
cli/utinix models start gemma-e2b      # or gemma-e4b, granite-h-1b
cli/utinix bench gemma-e2b             # same prompt, 256 tokens, 1 / 8 / 32 users
cli/utinix compare                     # 4 utility questions (one in Hindi) vs swift
cli/utinix models stop gemma-e2b
```

Measured on Spark A, 15 Dec 2026, vLLM 0.33, BF16, next to the running production models:

| Server | Model (Apache 2.0) | Memory (weights + KV) | First word, 1 user | tok/s, 1 user | tok/s total, 32 users | Answers (4 questions) |
|---|---|---|---|---|---|---|
| reason (today) | Qwen3.6-35B-A3B NVFP4 | ~33 GiB | 59 ms | 75 | 620 | baseline |
| gemma-e2b | Gemma 4 E2B | 9.0 + 2 GiB | 31 ms | 38 | 1,190 | matched swift on all 4 |
| granite-h-1b | Granite 4.0-H-1B | 2.7 + 1 GiB | 27 ms | 60 | 1,359 | echoed the rewrite; weak Hindi |
| gemma-e4b | Gemma 4 E4B | 14.3 + 2 GiB | 55 ms | 20 | 702 | matched reason on all 4 |

Read with care:
- One user is slower than `reason` for every candidate: on this box speed follows the bytes
  read per word, and `reason` reads only ~3B parameters in 4-bit.
- Many users is where the small ones win (Gemma E2B and Granite: about 2x the total).
- vLLM uses its Triton attention fallback for Gemma 4 on GB10 (no FlashInfer kernels for
  it on sm_121), so Gemma may get faster with a later vLLM. FP8 weights were not tried yet.
- Four questions are a smoke test, not a quality verdict: Proof decides before any candidate
  answers users.

## When it breaks

| Symptom | Check | Fix |
|---|---|---|
| Server exits during start or load | `$XDG_RUNTIME_DIR/utinix-forge/<server>.log` shows a memory profiling assertion | free memory, then `run-local.sh start <server>` for that one server |
| First word slow or `ModelTimeout` under load | Models dashboard: queue depth, `max_num_seqs` | vLLM caps reason/draft/swift together at 32 concurrent generations and queues the rest; expected at peaks; do not raise without budget |
| `ModelOverloaded` | vLLM returned 429/503 | only when vLLM rejects; check the server log |
| First token slow at low load | prefix cache hit rate, prompt length | keep the system prompt stable and first |
| MemAvailable under 34 GiB | `make forge-check`, other processes on the box | stop benchmarks and dev processes first; never another team's service without its owner |
