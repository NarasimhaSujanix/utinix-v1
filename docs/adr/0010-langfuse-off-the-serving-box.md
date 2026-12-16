# 0010. Langfuse off the serving box, and not before masking

- Status: Accepted
- Date: 2026-12-15
- Owner: Pulse (Lourdu Raju, Indra)
- Reviewers: leads, shield-proof

## Context

Plan 03 lists Langfuse for LLM traces, run off the serving box (it needs ClickHouse, Redis and
object storage; several GiB). LLM tracing tools record prompts and answers by default, which would
break I-1 (no user text in telemetry) unless every field is masked before it leaves the API. Pulse
is built so that no content can be exported at all: an attribute allowlist in code, the same
allowlist again in the collector, and a canary test.

## Decision

Pulse ships in P0 without Langfuse. Quality signals that need no content (answer outcome, refusal
type, citation check result, token counts, latency) are Prometheus metrics and span attributes.
Langfuse arrives in P1 on Spark B, not Spark A, and only after Shield's masker (I-6) runs before
any trace is written, with a canary test proving masked output.

## Alternatives considered

| Option | Why not |
|---|---|
| Langfuse on Spark A now | Takes several GiB from the 4 GiB observability budget; content risk |
| Arize Phoenix / OpenLLMetry | Same content problem; revisit with the research notes in the playbook |

## Switch trigger

Proof needs per-answer traces with masked content to debug quality, and Spark B is available.

## Consequences

P0 debugging uses traces without text; reproducing a bad answer needs the user's report or Proof's
recorded responses.
