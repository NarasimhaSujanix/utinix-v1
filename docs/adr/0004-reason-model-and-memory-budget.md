# 0004. Reason model and memory budget

- Status: Accepted
- Date: 2026-12-15
- Owner: Cortex + Forge (Lourdu Raju)
- Reviewers: leads, shield-proof (shares the box), weave

## Context

Spark A has 121.7 GiB of unified CPU/GPU memory. AGENTS.md requires at least 30 GiB free at all
times. Plan 03 section 3 picks Qwen3.6-35B-A3B NVFP4 (reason), bge-m3 (embed) and
Qwen3-Reranker-0.6B (rerank), and caps the sum of vLLM fractions at 0.65. Shield reserves 0.095.

Measured on 2026-12-15 with vLLM 0.33 (`make forge-smoke`): embed 8 ms, rerank of 20 passages
24 ms, first token of an answer ~80 ms, ~82 tok/s single-stream decode, 32 concurrent answers all
succeed at ~389 tok/s total, structured drafts valid 20/20.

vLLM mis-measures free memory on unified memory: with only `--gpu-memory-utilization 0.29` the
reason server took ~46 GiB against a 35 GiB budget.

## Decision

- One reason server serves three aliases: `reason` (thinking off), `draft` (thinking on, capped by
  `thinking_budget` 2048 inside `max_tokens` 8192) and `swift` (thinking off, 256 tokens).
- Fractions: reason 0.29, embed and rerank small, Shield 0.095 reserved; sum at most 0.65.
- Every chat server sets `kv_cache_gib`, rendered as `--kv-cache-memory-bytes`, so its size no
  longer depends on vLLM's profiling. Reason: weights 19.4 + activations 1.9 + graphs 1.3 +
  KV 10.5 GiB; measured ~31 GiB in use.
- Structured output uses xgrammar with `disable_any_whitespace` (without it the model padded JSON
  with thousands of spaces until it hit `max_tokens`).
- `make forge-check` enforces all of this in CI.

## Alternatives considered

| Option | Why not |
|---|---|
| gpt-oss-20b MXFP4 (plan fallback) | Not needed: the default fits and meets latency |
| Fraction only, no explicit KV size | Over-allocates by ~11 GiB on GB10 (measured) |
| Separate draft server | Doubles weight memory for the same model |

## Switch trigger

Reason fails the Proof gate by more than 3 points; a vLLM regression on sm_121 lasting two weeks;
first word p95 above 1.5 s at pilot load; or free memory below 34 GiB in normal operation.

## Consequences

Model memory is predictable and checked before start. Thinking can no longer eat the whole answer.
Raising `max_num_seqs` or the KV size needs `make forge-check` and a load test first.
