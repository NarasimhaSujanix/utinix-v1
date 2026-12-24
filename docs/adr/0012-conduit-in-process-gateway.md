# 0012. Conduit as an in-process gateway module (no LiteLLM)

- Status: Superseded by [0027](0027-conduit-gateway-on-litellm.md) (2026-12-24)
- Date: 2026-12-15
- Owner: Conduit (Dasharatha)
- Reviewers: leads, cortex-forge, weave, shield-proof

## Context

Every generation in the answer path must pass one front door that checks the caller, applies
quotas, routes to an alias and logs the request (plan 01 "Conduit", `conduit/README.md`). LiteLLM,
the usual choice, is excluded by ADR 0002 after two 2026 supply-chain compromises. Managed gateways
(Portkey, Cloudflare AI Gateway) send traffic or settings off the premises, which sovereign mode
forbids. In P0 there is one provider (local vLLM on Spark A, ADR 0016), one route and one API
process (ADR 0003). vLLM caps `reason`, `draft` and `swift` together at 32 concurrent generations
(`max_num_seqs`) and queues the rest, so a burst beyond 32 turns into slow first words, timeouts and
memory pressure instead of a clear "busy" answer.

## Decision

Conduit is a module inside the API process, offering `GatewayPort` (`stream`, `complete`) built on
Cortex's `ChatModelPort` types. All limiter state is in memory. Each request is admitted in this
order and denied at the first failing step; every step fails closed:

| # | Step | On failure |
|---|---|---|
| 1 | Verified `Caller` from Keystone (I-2) | 401 `unauthenticated` |
| 2 | Input limits: 1-64 messages, ≤ 200k characters, `max_tokens` 1..alias cap and above the alias's thinking budget (`draft`: 2,048), prompt estimate + output cap within the 32,768-token context | 400 `invalid_request` |
| 3 | Alias on the route: one route `general` = `reason`, `draft`, `swift` (AD-GW-02) | 403 `alias_not_allowed` |
| 4 | Limits from policy `gateway.limits` for the department scope, cached 30 s; one shared lookup per scope with a 2 s deadline; any error, timeout or malformed value denies, a stale value is never used | 503 `policy_unavailable` |
| 5 | Reserve prompt estimate + alias output cap on the user **and** the department token bucket, all or nothing | 429 `rate_limited` + `retry_after_s`; 413 `request_too_large` if it can never fit |
| 6 | Take one of 32 generation permits without waiting | 429 `overloaded`, `retry_after_s` 2; reserved tokens refunded |
| 7 | Circuit breaker per model server (`reason`, `draft` and `swift` share the `reason` server): 5 consecutive unavailable/timeout opens it for 30 s, then one half-open trial | 503 `model_unavailable` + `retry_after_s`; permit released, tokens refunded |
| 8 | Stream from Cortex with a 330 s backstop (above Cortex's longest deadline, `draft` 300 s) | mapped Cortex error, below |
| 9 | Always, in `finally`, before any `await`: release the permit, settle tokens, report the breaker, emit the `conduit.request` log event and span. Then close the Cortex stream and write the request-log row from its own task (5 s deadline) | never changes the caller's outcome |

The breaker is checked last, just before dispatch. If it were earlier and admitted its single
half-open trial, a later denial (policy, tokens, permits) would waste that trial and delay recovery
by a full cooldown. It is keyed by model server, not alias: one dead server fails every alias it
serves, so it trips after 5 failures, not 5 per alias. Only `unavailable` and `timeout` count as
failures; `ok` and `bad_output` count as success, because the server answered. `overloaded`,
`cancelled` and `error` are neutral: they neither count nor reset the failure count, so alternating
timeouts and 503s still trip it, and they free a half-open trial slot at once. A trial that never
reports expires after one cooldown.

When the caller passes an output schema, the answer is checked before `Finished` is passed on, as
Cortex's own `complete()` does: a `length` finish or text that is not valid JSON becomes 502
`model_bad_output`, so a caller never receives a finished stream holding half a JSON object.

Cortex's limits are mirrored in `GatewayConfig` (output caps, `draft`'s thinking budget, the server
behind each alias, the 32,768-token context) and pinned to `deploy/cortex/catalogue.yaml` by unit
tests, so requests Cortex or vLLM would refuse get a 400 here instead of a 502 from upstream. The
prompt estimate counts ASCII at 3 characters per token and every other character as a token, since
Devanagari runs about 1-2 characters per token in Qwen's tokenizer.

Step 9 does its bookkeeping before the first `await` because FastAPI runs on anyio, whose
cancellation is level-triggered: once a client disconnects, every later `await` in that request is
cancelled again. The request-log row is written by a separate task that the request's cancellation
cannot reach; `Gateway.flush()` waits for pending rows at shutdown.

The backstop is one total deadline, checked around each upstream step (`asyncio.timeout_at` around
every `__anext__`), never a cancel scope held across `yield`. It can therefore fire only while
Conduit waits on Cortex, never inside the caller's code.

Settling uses Cortex's reported `Usage`. Without it (cancel, client disconnect, timeout, error, or a
`Finished` with no usage), it charges the prompt estimate plus an estimate of the streamed text when
the server may have processed the prompt: text was streamed, or the outcome is `ok`, `cancelled` or
`timeout`. Otherwise it refunds the whole reservation. Either way no reservation is left behind.

The request-log row (AD-GW-10) holds alias, model, reserved/prompt/completion tokens, latency,
first-token time, outcome, an HMAC-SHA256 of the user id and the department; never content (I-1).
It is written for denied requests too. The `conduit.request` log event and trace span go through
Pulse's content filter and attribute allowlist.

Cortex errors map to: `ModelTimeout` → 504 `model_timeout`; `ModelUnavailable` → 503
`model_unavailable`; `ModelOverloaded` → 429 `overloaded` with its `retry_after_s`, or the
configured 2 s when vLLM sends no `Retry-After` (it does not on 429/503);
`InvalidModelOutput` → 502 `model_bad_output`; anything else → 502 `model_error`. Error messages
are constants and the SSE `error` event carries only `code` and `retry_after_s`.

AD-GW-11: sovereign mode is locked on and request-log retention is fixed at 180 days. Both are
enforced by the `GatewayConfig` type (one admissible value each), not by a switch.

Keystone's `Principal`, the Policy port and Vault's `GatewayRequestRepository` have not landed.
Conduit declares the minimum it needs as Protocols (`Caller`, `GatewayPolicyPort`,
`GatewayRequestSink`); the owners' types satisfy them structurally. Fakes are in `conduit/fakes.py`.

**Errors across the layer wall (to confirm with Weave).** Weave and Conduit are independent layers,
so Weave cannot import `GatewayError`. Two paths, both without new imports:

- *Before the first event* (admission failures): the API layer, which may import Conduit, maps
  `GatewayError.http_status` to the HTTP response.
- *Mid-stream:* Weave declares the `GatewayFailure` Protocol from `conduit/ports.py` in its own
  ports (as it does for `GatewayPort`), checks a caught exception with `isinstance`, sends
  `sse_error()` with its own `seq`, `message_id` and `ts`, and re-raises anything else.

Moving the error types into `utinix.contracts` would also work, but that package belongs to the
leads; it is the fallback if the structural route proves awkward in Weave.

**Open decision (with Policy).** Callers without a department share one `department:unassigned`
bucket, so one heavy user there can rate-limit the others. It stays shared for now, because it fails
closed: their total stays bounded. The alternatives are to skip the department bucket for them, or to
key it per user. Policy decides, and the outcome is recorded here.

## Alternatives considered

| Option | Why not |
|---|---|
| LiteLLM proxy or SDK | Excluded by ADR 0002 (two 2026 supply-chain compromises) |
| Managed gateway (Portkey, Cloudflare AI Gateway) | Traffic and settings leave the premises (sovereign mode); Cloudflare's June 2025 outage came from a shared KV store its gateway depended on |
| Separate gateway service (own process, Envoy AI Gateway) | A network hop and a service to run for one provider and one route; nothing to isolate yet |
| Redis-backed buckets and permit count now | One API process in P0; a shared store adds a dependency that must itself fail closed |
| `asyncio.Semaphore` that queues past 32 | Queues into memory pressure and slow first words; the UI needs an immediate 429 with `retry_after_s` |

## Switch trigger

- More than 3 providers or more than 20 routes: revisit a separate router (Agent Router).
- More than one API process or replica: move buckets and the permit count to a shared store with an
  atomic check-and-debit script and a fail-closed posture.
- Token drift above 15% between reservation estimates and Cortex-reported usage over a week:
  revisit the estimator.

## Consequences

- Easier: no network hop, no extra service, typed errors that map to one HTTP status and SSE code.
- Harder: limiter state is lost on restart (buckets refill full; acceptable for P0). Horizontal
  scaling needs the shared store above first.
- Must verify: load-shed at 48 concurrent requests admits 32 and answers 16 with 429; no content in
  the request log or log events; every answer-path model call goes through Conduit. The import-linter
  wall that stops Weave calling Cortex chat directly is a follow-up with the leads.
- Follow-ups, out of this PR: `/admin/v1/gateway/*` endpoints and contract (with Joel); Vault's
  `GatewayRequestRepository` (Indra); gateway metrics in Pulse; embed and rerank through the gateway.
