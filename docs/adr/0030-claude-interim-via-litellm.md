# 0030. Claude as an interim chat model, through the LiteLLM proxy

- Status: Proposed. The lead's direction is recorded below; the conditions must be met before the
  first use with real data.
- Date: 2026-12-24
- Owner: Cortex/Forge (Lourdu Raju) + Conduit (Dasharatha)
- Reviewers: leads, Shield + Proof (Kartick), Converse chat (Ajith), Vault (Indra)
- Builds on: [0027](0027-conduit-gateway-on-litellm.md) (the LiteLLM proxy). An exception to
  0012 AD-GW-11 (sovereign mode) and to the residency intent of I-11, for the interim only.
- Alternative kept open: Ajith's Cortex adapter, #517–#520 (Option B below).

## Context

Our own models are not yet good enough for every answer. The leads want Utinix to answer with
Claude until they are. ADR 0027 put the LiteLLM proxy between Cortex and vLLM, for the `reason`
server only. LiteLLM can serve the same model name, `reason`, from Claude instead, so Weave,
Conduit and Cortex callers don't change.

> **Decision record (24 Dec 2026, lead).** Go with Claude through the LiteLLM proxy (Option A).
> **Real user data may be used for a while, until our own models are ready.** Ajith's Option B
> PRs stay open, as the fallback.

## Decision

1. **Same path, a different upstream.** A second generated proxy config maps `reason` to Claude
   (`anthropic/claude-opus-5-5`). LiteLLM is started with it through a compose override
   (`docker-compose.anthropic.yaml`). The default compose stays local-only, with no egress. Going
   back means restarting the proxy without the override; no code change.
2. **Only generation leaves.** Embeddings, reranking and the guard model (Qwen3Guard) stay on our
   vLLM. Retrieval, permissions (I-5) and Shield's safety check run on our hardware as today.
3. **Egress to Anthropic only, without reading the traffic.** The proxy stays on its internal
   network. In Claude mode, `api.anthropic.com` resolves inside the container to a relay on the
   network's gateway address. The relay is nginx in stream mode with `ssl_preread`, using an image
   already on Spark A. It forwards a TLS connection only when its SNI is `api.anthropic.com` and
   drops anything else. TLS stays end to end: the relay never sees content and keeps no log.
4. **The app knows the mode.**
   - The API must be started with `UTINIX_CHAT_UPSTREAM=anthropic` when the proxy serves Claude.
     At start-up it asks the proxy which model it serves and refuses to start on a mismatch.
   - Every Cortex call record and every Conduit audit row carries the provider (`anthropic` or
     `local`). A CERT-In incident (6 h clock) can then show which requests left the premises.
5. **Users are told.** While the mode is on, the chat rail shows "Claude (Anthropic) · interim:
   answers are processed outside your network" instead of "on-premise".
6. **No secrets in the repo.** The Anthropic API key is a secret, kept in a gitignored `.env` or a
   deployment secret. The proxy keeps its content-logging and telemetry settings off (ADR 0027).

## Keeping the two paths apart, and seeing which one is live

There are three modes, and one command picks each. Only one is live at a time.

| Mode | Command | Answer generation goes to | Leaves the premises |
|---|---|---|---|
| Direct | `utinix litellm off` | our vLLM, no proxy | nothing |
| Local via LiteLLM | `utinix litellm on` | proxy → our vLLM | nothing |
| Claude via LiteLLM | `utinix litellm claude` (after the conditions below) | proxy → Anthropic | question + passages |

The proxy's settings for the two LiteLLM modes are two separate generated files. The Claude one
is used only through the compose override, and the API refuses to start if its mode doesn't
match what the proxy says it serves. So the app can't run Claude without knowing it.

Where anyone can see the live path:

- **Work console, LiteLLM row:** "API engine litellm · upstream local" or "· upstream
  anthropic".
- **Console trace, "Gateway engine" step:** "LiteLLM → vLLM 'reason' (on our hardware)" or
  "LiteLLM → Claude (Anthropic, leaves the network)". Every gateway step names the provider.
- **Audit:** each Conduit row and Cortex call record carries `provider` (`local` or
  `anthropic`), so an incident review can list exactly which requests left.
- **Pulse/Grafana:** model calls counted by provider, never content.
- **Chat screen:** the notice in Decision 5, shown only in Claude mode.
- **CLI:** `utinix litellm status` prints the saved engine and the upstream.

Switching between modes is a proxy restart plus an API restart, a few seconds of downtime.
Retrieval, permissions and the guard never move.

## What leaves the premises in Claude mode

- The user's question and the conversation so far. Aadhaar, phone and consumer numbers are
  already masked at ingress (I-6); names and free text are not.
- The retrieved passages used to answer. Shield's document view keeps names, addresses and
  emails, so those go too.
- Nothing else: no identity (I-2 holds, because the request carries no user id), no audit rows,
  no files.

## Conditions before the first use with real data

1. **Terms.** Anthropic's commercial terms for this use are reviewed and recorded here by the
   lead: retention, training use, zero-retention option and processing region.
2. **Egress relay and start-up check** (Decision 3 and 4) are merged and tested on Spark A. The
   test proves an outbound call to any host other than `api.anthropic.com` fails.
3. **Provider stamp and UI notice** (Decision 4 and 5) are merged.
4. **A real-key test** of swift, reason and draft against Cortex's deadlines. Claude thinks before
   it answers, and that thinking counts against `max_tokens`. swift (256 tokens, 5 s first token)
   is the tightest, so alias budgets for Claude are set from measurements, not guessed.
5. **Expiry.** This mode is reviewed on **31 Jan 2027**, or as soon as our own model passes the
   Proof gate, whichever comes first. Proof results on Claude are not evidence for our models.

## Invariants

- **I-1:** our logs stay content-free (proxy settings and relay, ADR 0027). Anthropic's handling is
  governed by condition 1.
- **I-2:** unaffected; identity never leaves.
- **I-5:** unaffected; permissions stay in the retrieval SQL, on our hardware.
- **I-6:** holds for the identifiers it names; condition 1 covers the rest of the text.
- **I-11:** our 180-day logs stay in India. Processing content outside India is the explicit,
  time-boxed exception this ADR records.
- **I-7:** unaffected; no tools are sent to the model.

## Alternatives

| Option | Status |
|---|---|
| **B. Ajith's Cortex adapter** (#517–#520): the anthropic SDK in Cortex; Claude also serves guard; keyword-only retrieval | **Kept open** as the fallback. Bigger change: retrieval changes and needs a re-ingest to switch back, the safety check moves off-premises, and it adds a new dependency |
| Wait for our own models | Rejected by the leads for now |
| Claude with full egress (no relay) | Rejected: a compromised proxy image could reach any host |

## Switching back

Restart the proxy with the default compose (no override), and unset `UTINIX_CHAT_UPSTREAM`. No
re-ingest is needed: retrieval never changed. Then mark this ADR Superseded.
