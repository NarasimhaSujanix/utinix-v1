# 0030. Claude as an interim model in the chat's model menu, through the LiteLLM proxy

- Status: Proposed. The lead's direction is recorded below; the conditions must be met before the
  first use with real data.
- Date: 2026-12-24 (revised 2026-12-28: a model the user picks, not a mode switch or a fallback)
- Owner: Cortex/Forge (Lourdu Raju) + Conduit (Dasharatha)
- Reviewers: leads, Shield + Proof (Kartick), Converse chat (Ajith), Vault (Indra)
- Builds on: [0027](0027-conduit-gateway-on-litellm.md) (the LiteLLM proxy). An exception to
  0012 AD-GW-11 (sovereign mode) and to the residency intent of I-11, for the interim only, and
  only for the questions a user asks with Claude.
- Alternative kept open: Ajith's Cortex adapter, #517–#520 (Option B below).

## Context

Our own models are not yet good enough for every answer. The leads want users to be able to get
answers from Claude until they are. ADR 0027 put the LiteLLM proxy between Cortex and vLLM. LiteLLM
can serve more than one model behind the same address, so Claude can sit beside our own `reason`.

> **Decision record (24 Dec 2026, lead).** Go with Claude through the LiteLLM proxy (Option A).
> **Real user data may be used for a while, until our own models are ready.** Ajith's Option B
> PRs stay open, as the fallback.
>
> **Revised (28 Dec 2026, lead).** No automatic fallback and no separate route. Claude is one
> more alias, like `reason`, `swift` and `draft`, on the same general route. It is used only when
> a user picks it in the model menu; otherwise everything stays on our own models.

## Decision

1. **One more alias, `claude`.** The Cortex catalogue gains an `external` section (a model that
   runs nowhere on the box) and an alias `claude` on it. Callers name the alias, as for every
   other model; the flow is unchanged: Weave → Conduit → Cortex → LiteLLM proxy → model.
2. **The user picks it.** `GET /api/v1/models` lists Claude only while it is switched on. The chat
   sends the picked model as `modelId`. Any value that starts with `claude` writes that
   question's answer (grounded or general) with the `claude` alias; any other value uses our
   `reason`. **The alias is Claude Haiku only** (lead, 28 Dec 2026): a screen may list other
   Claude models, but whichever one a user picks, Haiku answers. The catalogue refuses any other
   Claude model at load, so a larger one is a code change with an ADR, never a config edit. Picking Claude while it is off is
   refused (400 `model_unavailable`), never answered quietly by another model.
3. **Only the answer leaves.** The lane and rewrite steps (`swift`), the safety check (`guard`),
   embeddings, reranking and retrieval stay on our hardware for every question. The catalogue
   refuses to put `reason`, `swift`, `draft`, `guard`, `embed` or `rerank` on an external model.
4. **Conduit treats it like any alias.** Same identity, input limits, token buckets, 32 permits and
   audit row. It has its own circuit breaker (`alias_server: claude`). It is on the general route
   only when the deployment sets `external_models=True`; otherwise the gateway refuses it at
   start-up. The audit row's `alias` column says `claude`, and `model` gives the served model id,
   so an incident review (CERT-In, 6 h clock) can list exactly which requests left. No migration.
5. **Egress to Anthropic only, without reading the traffic.** The proxy stays on its internal
   network. With the Claude override (`deploy/litellm/docker-compose.claude.yaml`),
   `api.anthropic.com` resolves inside the container to a relay on the network's gateway address:
   nginx in stream mode with `ssl_preread`, which forwards a TLS connection only when its server
   name is `api.anthropic.com` and drops every other. TLS stays end to end: the relay never sees
   content, holds no key and keeps no log. Without the override the proxy has no Claude entry and
   no way out.
6. **No retries, no cooldown, no background prompts.** The Claude proxy config sets
   `num_retries: 0` (a retry is a second bill) and `disable_cooldowns: true` (measured: otherwise
   one failed call parks the model and the next call gets a false 429 "busy"; Conduit's circuit
   breaker does this job). It also turns off LiteLLM's 5-minute background health check for Claude,
   which sends a real prompt. Content logging and telemetry stay off (ADR 0027).
7. **Users are told.** Wherever Claude shows in the menu, it says the question is sent outside the
   network, and the selected-model button is marked.

## Four locks; all must be open

| Lock | Where | Default |
|---|---|---|
| The Anthropic key | `~/.local/state/utinix-dev/anthropic-api-key`, mode 600, written by the lead; never in the repo, never typed by an agent | absent |
| The proxy serves Claude, with one way out | `utinix litellm claude on` starts the proxy with the override | off |
| The API offers it | `UTINIX_CLAUDE=on`, refused at start-up unless `UTINIX_GATEWAY_ENGINE=litellm`. Without it the `claude` model has no address at all | off |
| The user picks it | the chat's model menu, per question | `reason` |

`utinix litellm claude off` closes the first three again: the proxy restarts without Claude and
without its way out, and the API restarts without Claude in the menu.

## What leaves the premises when a user picks Claude

- That question and the conversation so far. Aadhaar, phone and consumer numbers are already
  masked at ingress (I-6); names and free text are not.
- The retrieved passages used to answer. Shield's document view keeps names, addresses and
  emails, so those go too.
- Nothing else: no identity (the request carries no user id, I-2), no audit rows, no files.
  Questions asked with our own model never leave.

## Conditions before the first use with real data

1. **Terms.** Anthropic's commercial terms for this use are reviewed and recorded here by the
   lead: retention, training use, zero-retention option and processing region.
2. **A real-key test** of the `claude` alias against Cortex's deadlines and the answer schema
   (LiteLLM turns `response_format: json_schema` into Anthropic's structured output; not yet
   verified with a real key).
3. **Expiry.** Reviewed on **31 Jan 2027**, or as soon as our own model passes the Proof gate,
   whichever comes first. Proof results on Claude are not evidence for our models.

Verified without a key (28 Dec 2026, Spark A, a throwaway second proxy beside the live one): the
proxy lists `reason` and `claude`; a Claude call reaches the real Anthropic API through the relay
(Anthropic answered `invalid x-api-key` to a dummy key); `reason` still answers from our vLLM
through the same proxy; the relay passes Anthropic's certificate unchanged and drops any other
server name or none; the proxy still cannot reach 1.1.1.1, the LAN or any other port. Cortex's
own request body (plain and with an answer schema) is accepted by the proxy and reaches Anthropic.

## Invariants

- **I-1:** our logs stay content-free (proxy settings and relay, ADR 0027). Anthropic's handling is
  governed by condition 1.
- **I-2:** unaffected; identity never leaves.
- **I-5:** unaffected; permissions stay in the retrieval SQL, on our hardware.
- **I-6:** holds for the identifiers it names; condition 1 covers the rest of the text.
- **I-11:** our 180-day logs stay in India. Processing a Claude question outside India is the
  explicit, time-boxed exception this ADR records.
- **I-7:** unaffected; no tools are sent to the model.

## Alternatives

| Option | Status |
|---|---|
| **B. Ajith's Cortex adapter** (#517–#520): the anthropic SDK in Cortex; Claude also serves guard; keyword-only retrieval | **Kept open** as the fallback. Bigger change: retrieval changes and needs a re-ingest, the safety check moves off-premises, and it adds a dependency |
| Automatic fallback to Claude when our model fails | Rejected (28 Dec): users would not know which questions left |
| A separate route for Claude | Rejected (28 Dec): one route; the model menu is the choice |
| A mode switch that serves `reason` from Claude | Rejected (28 Dec): every question would leave, and the app could not tell |
| Claude with full egress (no relay) | Rejected: a compromised proxy image could reach any host |

## Switching back

`utinix litellm claude off`. No re-ingest: retrieval never changed. When our own model passes the
Proof gate, remove the `external` entry and the `claude` alias, and mark this ADR Superseded.
