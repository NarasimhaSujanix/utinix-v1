# 0016. vLLM 0.33 for all three model servers

- Status: Accepted
- Date: 2026-12-15
- Owner: Cortex + Forge (Lourdu Raju)
- Reviewers: leads, lens

## Context

Plan 03 picks vLLM 0.31.0 from the NGC 26.10 container, and its day plan serves bge-m3 on TEI.
On Spark A a working vLLM 0.33.0 (aarch64, sm_121) already existed in a pinned Python environment,
and vLLM's pooling runner serves both bge-m3 embeddings and the Qwen3 reranker.

## Decision

All three servers (reason, embed, rerank) run vLLM 0.33.0 from the environment at
`VLLM_VENV` (default `~/llm-prod/serving/.venv`), started by `deploy/cortex/run-local.sh` with the
args rendered from `catalogue.yaml`. TEI is not used. When k3s arrives (ADR 0003) the same version
is packaged in one image, pinned by digest.

## Alternatives considered

| Option | Why not |
|---|---|
| NGC vLLM 0.31 container | Image pull and container runtime work before the first answer; 0.33 measured fine |
| TEI for embeddings | A second serving stack to patch and monitor; vLLM pooling measured 8 ms per query |

## Switch trigger

A vLLM 0.33 defect on sm_121 without a workaround, or embed p95 above 50 ms at pilot load.

## Consequences

One serving stack, one metrics format, one upgrade path. The environment is not yet reproducible
from the repo: record its exact package list before the next upgrade.
