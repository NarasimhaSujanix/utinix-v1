# 0027. Conduit's gateway engine: adopt LiteLLM (as a Docker proxy)

- Status: Accepted
- Date: 2026-12-23 (revised 2026-12-24 after review; accepted 2026-12-24)
- Owner: Conduit (Dasharatha) + Cortex/Forge (Lourdu Raju) — co-owned. The container and network
  setup in `deploy/litellm/` is Bedrock/Forge's.
- Reviewers: leads, cortex-forge, weave, shield-proof
- Supersedes: [0012](0012-conduit-in-process-gateway.md).
- Relaxes: [0002](0002-licence-policy.md) (the LiteLLM exception is recorded there) and the
  `litellm` rule in `renovate.json`; also the LiteLLM exclusions in plans 01, 02 and 03 (see "Plans
  overridden"; the plan PDFs are not regenerated, this ADR is the override).
- Implementation: PR #522 (`deploy/litellm/`, config generator, engine switch; off by default).
  Cortex and container follow-ups: #521.

## Context

ADR 0012 built a bespoke in-process gateway and excluded LiteLLM — ADR 0002 excluded it after two
2026 supply-chain compromises, and managed gateways break sovereign mode. That gateway shipped
(PR #35) and is live on Spark A.

Leadership has since decided to adopt **LiteLLM** as the product's AI gateway engine for Conduit.

> **Decision record.** Decided at a leadership meeting on **23 Dec 2026**, held **offline (in
> person)**; attendees: the **MD, leads and the ML team**. No written minutes (offline). This ADR
> is the written form of that decision. **Accepted on 24 Dec 2026** by the lead (Lourdu Raju) on
> the MD's final decision. The MD's written confirmation (email or Teams) is to be linked here by
> the owner.

This is a leadership-level acceptance of the supply-chain risk 0002/0012 avoided. It is **not** an
acceptance of dropping the controls Conduit enforces (I-1 content-free logging, sovereign no-egress,
fail-closed admission, Keystone identity) — those are CERT-In / data-residency obligations and are
kept.

## Decision: LiteLLM runs as its official Docker image (a proxy), not as a code import

LiteLLM is deployed as its **official container image**, mirrored into our own registry and
deployed by digest, run as a **proxy**, using the same container machinery as every other service
(ADR 0015 fleet console, ADR 0003 local-then-k3s). **We do not `import litellm` anywhere in our
code.**

```text
Weave → CONDUIT (policy brain) → Cortex OpenAI-compatible client → LiteLLM proxy (Docker) → vLLM reason
                                              Conduit writes 1 content-free row → Vault (I-1)
Cortex → vLLM embed / rerank / guard          (direct, never through the proxy)
```

**Why the proxy and not an in-process import.** Both were considered. The proxy is chosen because it
keeps the banned package **entirely out of our codebase** — it runs in an isolated,
network-restricted container, never imported into our Python. That is the strongest supply-chain
posture (the exact risk 0002 cared about) and it deploys like any other service. Our backend only
makes a normal OpenAI-style HTTP call to it (through Cortex, the layer permitted to use `httpx`).

## What the proxy does, and what stays in Conduit

The proxy does **only** what LiteLLM has a real, ready feature for; everything else — anything with
no LiteLLM feature, or a regulatory rule — **stays in Conduit, unchanged**.

| Gateway job | Where it runs | Why |
|---|---|---|
| Call the model (dispatch to vLLM `reason`) | **LiteLLM proxy** | core LiteLLM feature |
| Concurrency cap (32, shed over, no queue) | **Conduit** (authoritative) + proxy per-model `max_parallel_requests: 32` as a **backstop** | measured: the proxy **queues ~4 s, then 429s** with no `Retry-After`, which is not 0012's "no queue"; Conduit sheds instantly, refunds tokens and records the outcome. Conduit's permit is **not retired** |
| Turn off content logging / telemetry | **LiteLLM proxy** (config) | ready flags |
| Identity = verified Keystone `Caller` (I-2) | **Conduit** | LiteLLM has no concept of our session identity |
| Input limits (≤64 msgs, ≤200k chars, context fit) | **Conduit** | no LiteLLM setting exists |
| Per-user + per-dept **atomic** token buckets | **Conduit** | LiteLLM rate limits are per-key, post-hoc, approximate — not our reserve/refund |
| Route allow-list / tool-call gate (#170) | **Conduit** | no LiteLLM feature; the proxy only sees the server name `reason` for every alias |
| Circuit breaker, per-alias deadlines | **Conduit** / **Cortex** | LiteLLM's cooldowns and retries would retry generations; it runs with no fallbacks |
| I-1 content-free audit row → Vault | **Conduit** | our schema, our DB; single source of truth |
| Embeddings, reranking, guard | **Cortex → vLLM direct** (`VLLMCortex`) | not chat-gateway traffic; the proxy lists only `reason` |

Forcing the Conduit rows into LiteLLM would mean re-writing Conduit's (tested, compliant) logic as
LiteLLM hooks for no behavioural gain — explicitly not done.

## No bypass of Conduit (I-2)

Conduit's controls only mean something if the chat model is reachable only through it:

1. The proxy listens on **an internal Docker network only** (`172.30.27.10:4000`; it has no host
   port), never the LAN.
2. It **requires a `master_key`** (LiteLLM refuses to start without one). The key is stored like our
   other secrets (a gitignored `.env` locally, a secret in deployment), never in the repo. Cortex
   sends it as `Authorization: Bearer` to the proxy's origin only (`VLLMCortex(proxy_auth=...)`,
   PR #522); embed, rerank and guard never see it.
3. Once the switch is on, vLLM's **chat port accepts connections from the proxy only**
   (Bedrock/Forge, #521). The embed, rerank and guard ports are separate and unaffected.
4. A smoke test proves a call to the proxy **without the key is refused** (`401`, in PR #522) and,
   on Spark, that a **direct call to vLLM's chat port is refused** (#521).

## Database — none (DB-less)

The proxy runs **without a database**. LiteLLM needs one only for its own keys, teams, budgets,
spend rows and Admin UI, none of which we use: Conduit owns identity, limits, token buckets and the
I-1 audit row, which already records tokens per call. So there is **one database, Vault**, written
by Conduit, and no DDL from the LiteLLM supply chain in it. Without a database LiteLLM keeps
nothing on disk: its settings come from the generated YAML and its concurrency count is in memory.

If a LiteLLM cost view is ever wanted, it is a later amendment to this ADR (a restricted `litellm`
schema in Vault's Postgres, with Indra's sign-off), not part of P0.

## Sovereign posture and image provenance

Set in `deploy/litellm/` (config + container env) and checked by smoke tests:

1. `telemetry: false` — no usage beacons.
2. `LITELLM_LOCAL_MODEL_COST_MAP=True` — no GitHub cost-map fetch at import.
3. `turn_off_message_logging: true`, empty callbacks — no prompt/response ever stored.
4. `model_list` is local vLLM only; no provider keys. Serving an external model (e.g. Claude as an
   interim) is a separate decision with different risk, for its own ADR (the next free number; 0029 is taken by artifacts), not this one.

Before the switch is turned on (Bedrock/Forge, #521):

- **Image provenance.** Pulling from `ghcr.io/berriai` at deploy time is egress. The image is
  **pinned by digest** (LiteLLM 1.112.1, done). Still open: **mirror it into our own registry**,
  deploy from there, and scan it on every bump.
- **Egress blocked** (done, verified on Spark A, 24 Dec 2026). The proxy sits on an
  `internal: true` Docker network with no route out. Outbound calls to the internet, DNS, the
  model providers and the LAN all fail, so it works under ADR 0003 with no host firewall and no
  sudo. vLLM listens on 127.0.0.1 only. A locked-down relay (Caddy, read-only, non-root, no access
  log) listens on the network's gateway address and forwards only the chat paths. That relay is
  the proxy's only route to vLLM, and it isn't on the LAN.
- **Read-only root filesystem and a non-root user** (done): both containers run as 65532 with a
  read-only root, `tmpfs` for `/tmp` only, all capabilities dropped and `no-new-privileges`.

## Licence (ADR 0002 rule 5)

The image is **MIT**, except its `enterprise/` subtree (commercial). A Python import contract cannot
police what is inside an image, so we commit to:

- running with **no `LITELLM_LICENSE`** and **no enterprise features** (virtual-key SSO, audit
  logs, etc. are not used);
- a **licence scan of the image** on every bump, alongside the vulnerability scan;
- **never importing `litellm`** in our code — an import-linter `forbidden` contract: no layer
  imports `litellm` (including `utinix_server`). With the composition-root `httpx` contract, the
  suite goes from 8 to **10**.

## Plans overridden

Per AGENTS.md a plan change needs an ADR; this overrides:

- **Plan 01 (production plan):** p.6 — the layer table's Conduit row ("Thin in-house gateway") and
  the note below it ("Thin gateway over LiteLLM for Conduit…", the supply-chain / CVE paragraph);
  p.21 — the risk-register row "Gateway or third-party supply-chain" ("No LiteLLM. Digest pins…").
- **Plan 02 (layer tool options):** p.4 — the Conduit row of the layer summary table; pp.24–25 — the
  LiteLLM v1.113.0 entry and the open question "If LiteLLM is reconsidered…".
- **Plan 03 (implementation plan):** §3.1 "The thirteen platform layers", p.8 — the Conduit row
  ("In-process gateway — LiteLLM is excluded").

## Consequences

**Positive.** The banned package **never enters our Python** — it lives only in a sandboxed,
digest-pinned, egress-blocked container, which is a stronger supply-chain stance than importing it.
Deploys with the existing container tooling. Adding models, servers or providers becomes a config
change (the proxy config is generated from the catalogue).

**Honest trade for our own model.** No code is retired. For local vLLM alone, the gain is that
provider flexibility, against an extra hop and a banned dependency in a container. That is a fair
trade only if we actually want other models or providers behind the same endpoint.

**The standing cost.** We run a container built from a dependency banned for two 2026 supply-chain
compromises. Conditional on: image **mirrored and digest-pinned** (no floating tags), **scanned**
(vulnerabilities + licence) on every bump, a **named CVE owner**, **no `litellm` import** in our code
(contract above), the sovereign settings, egress blocked, and one extra network hop.

**Unchanged:** `GatewayPort`, `ChatModelPort`, `VLLMCortex`, Weave, Vault's request-log repo and
`GatewayRequestRecord`. The stored audit row and the SSE contract stay identical.

## Alternatives

1. **In-process SDK import** (`import litellm` in Cortex). Rejected: puts the banned package inside
   our codebase; the container keeps it out.
2. **LiteLLM proxy as the whole front door, no Conduit.** Rejected: drops I-1 and sovereign egress
   (regulatory), and re-implements Conduit's policy as proxy hooks for no gain.
3. **Keep the bespoke gateway (0012).** What we reverse, per the leadership decision.

## Switch trigger / what reverses this

**No code is retired by the proxy design.** `VLLMCortex` stays the HTTP client in both modes, and
`UTINIX_GATEWAY_ENGINE=vllm` keeps the direct path as the instant rollback. So the trigger compares
the proxy against that direct path, not against retired code:

- revisit 0012 if a further LiteLLM supply-chain incident occurs after adoption;
- revisit if the extra hop misses the latency budget (step 5), or if operating the proxy (image
  mirror, scans, config upkeep) costs more than the provider flexibility it gives.

Reversal is forced immediately if an audit finds request content in a log or any off-prem egress.

## Migration (`GatewayPort` and `ChatModelPort` held stable)

0. This ADR Accepted, ADR 0002 and `renovate.json` updated: **done 24 Dec 2026**. Plans 01–03 are
   overridden by this ADR at the anchors above. Still open (#521): the image mirrored,
   digest-pinned and scanned.
1. Stand up the LiteLLM proxy container from `deploy/litellm/` (PR #522) in the testing env, beside
   the vLLM servers: `--num_workers 1`, master key from a secret, no database. The proxy's `litellm-config.yaml` is **generated from `deploy/cortex/catalogue.yaml`**
   (with a drift test) and lists one model, `reason`. Cortex sends the server name `reason` for
   every alias, and the per-alias vLLM fields (`chat_template_kwargs.enable_thinking`,
   `thinking_token_budget`, `response_format`) **pass through the proxy unchanged** (verified).
2. Point Cortex's chat dispatch at the proxy (`UTINIX_GATEWAY_ENGINE=litellm|vllm`, default `vllm`
   for instant rollback) — for the **chat server only**; embeddings, reranking and guard stay direct
   to vLLM. Cortex sends the bearer key to the proxy only (PR #522). Conduit unchanged.
3. Add the `no-litellm-import` import-linter contract, also covering `utinix_server`, and a
   `no-httpx-in-composition-root` contract (8 → 10) — in PR #522.
4. **Parity gate — two parts.** (a) Conduit's **265** unit tests (fake models) prove admission is
   unaffected and must stay green. (b) Proxy smoke tests prove the proxy path matches `VLLMCortex`:
   - strict `json_schema` `response_format` arrives at vLLM identical — **verified** (stub);
   - `usage` totals via the proxy equal vLLM's — **verified** (stub);
   - per-alias thinking fields reach vLLM — **verified** (stub);
   - a client hang-up aborts the vLLM generation — **verified** (stub);
   - no prompt text in proxy logs, on the happy path and on an upstream-error path; a call without
     the key gets `401` — **verified**;
   - a stream cut mid-way surfaces as the same error to Conduit — **verified** on Spark A after a
     Cortex fix. The proxy reports a lost vLLM connection in-band, as `litellm.APIConnectionError`.
     Cortex now maps that to `ModelUnavailable`, the error a direct cut raises;
   - reasoning/thinking tokens pass through (#264) — **verified** on real vLLM (identical);
   - TTFT with and without the proxy, against the P0 target of **p50 < 3 s at 10 concurrent** —
     **verified** on Spark A: p50 about 135 ms direct and 200–225 ms through the proxy;
   - on real vLLM, also verified: usage identical (forced output), a client hang-up frees the vLLM
     slot, and the 32 backstop holds on 1.112.1. `deploy/litellm/parity_spark.py` runs them all.
5. Live Spark A re-run (happy path, 32-concurrency shed, auth/CSRF) with the extra hop inside the
   latency budget. Conduit's concurrency permit **stays authoritative**; the proxy's cap is a
   backstop. Revisit only if the API ever runs multi-process.
