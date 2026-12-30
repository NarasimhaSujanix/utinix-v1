# Conduit (`backend/src/utinix/conduit`)

Owner: **Dasharatha** · Team: `@SujanixPvtLtd/conduit`

The in-process AI gateway: the single front door every model call passes through. It checks who is
calling, applies quotas and budgets, routes to the right model alias, and logs the request. It is a
module inside the API, not a separate service. It decides; the LiteLLM proxy (ADR 0027) only
carries the call to the model. Claude is one more alias, used only when a user picks it (ADR 0030).

## Where you work

- `conduit/`: routes, model allow-list, per-user and per-department token buckets, concurrency cap,
  request log, gateway policies.
- Never: call model servers yourself (Cortex owns the client), read raw prompts into logs (I-1).

## Ports

| Direction | Port | Counterpart |
|---|---|---|
| consumes | `Principal` from `keystone.current_user()` | Keystone (Rajesh) |
| consumes | `ChatModelPort` per alias | Cortex (Lourdu Raju) |
| consumes | `policy.get("gateway.*", scope)` | Policy (Kartick) |
| offers | `GatewayPort.stream(principal, alias, messages, ...)` with limits applied | Weave (Madhan) |
| writes via | Vault `GatewayRequestRepository` (metadata only, HMAC user) | Vault (Indra) |

## P0 scope

- **AD-GW-02** Routes (one general route, read-only in the console)
- **AD-GW-10** Request log: model, alias, tokens, latency, outcome, HMAC user — never content
  - Each row also stores `provider` (`local` or e.g. `anthropic`), `cost_inr` (tokens × the
    catalogue price at the time; NULL with no price, and NULL when the stream did not finish, as
    its token count is then an estimate) and `litellm_call_id` (LiteLLM's `x-litellm-call-id`,
    kept from the reply headers even when the proxy refuses (429, 502), the stream is cut, times out or the user leaves; NULL
    with the direct engine), so the nightly check can join the proxy's spend log (ADR 0033,
    #579). For a row with a call id but no cost, #584 takes the cost from that spend log. The lookup comes from `utinix_server.main.pricing_from_catalogue`.
- **AD-GW-11** Gateway policies: sovereign mode locked on, retention 180 d fixed
- Model allow-list; per-user token buckets; global cap of 32 concurrent generations
- Overload returns **429** with `retry_after_s` so the UI shows "busy, retry in N s" instead of queuing into OOM

## P0 build order

| Day | Build |
|---|---|
| 2–3 | `conduit/ports.py` + fake; allow-list and alias routing against the Cortex fake |
| 4–5 | Token buckets and the 32-stream semaphore; 429 + `error` SSE event shape with Madhan |
| 6–7 | Request log rows via Vault; admin endpoints for routes, log, policies with Joel |
| 9 | Load-shed test at 48 concurrent: excess requests get 429, MemAvailable stays ≥ 30 GiB |

## Done for P0

Every model call in the answer path goes through Conduit (import-linter keeps it that way); the request
log shows no content; the load-shed test passes.

## Design (P0)

Decided in [ADR 0012](../../../../docs/adr/0012-conduit-in-process-gateway.md): admission order,
fail-closed rules, token settling and switch triggers.

Admission order, denied at the first failing step: caller (401), input limits (400), alias on the
route (403), policy limits (503), one question from the user's request bucket (429; answer calls
only, POL-GW-01), token reservation (429/413), one of 32 permits (429), the alias's own cap
(Claude: 8, 429), then the circuit breaker last, just before dispatch (503; permits are released,
tokens refunded and the question given back).

| Module | Holds |
|---|---|
| `ports.py` | `GatewayPort` (offered); `Caller`, `GatewayPolicyPort`, `GatewayRequestSink`, `Clock` (consumed, until Keystone, Policy and Vault publish theirs); `GatewayRequestRecord` |
| `errors.py` | `GatewayError` and its subclasses, each with a wire `code`, HTTP status and `retry_after_s` |
| `config.py` | `GatewayConfig`: route, Cortex's limits mirrored from the catalogue (output caps, thinking budget, server per alias, context window), timeouts; sovereign mode and 180-day retention locked |
| `fakes.py` | A fake for every port, with production semantics |
| `api.py` | `Gateway`, the orchestrator; the API layer wires it to Cortex, Policy and Vault |
| `internal/` | Token buckets, the 32-permit limiter, the circuit breaker, policy limits cache, request-log writer |

| Code | HTTP | When |
|---|---|---|
| `unauthenticated` | 401 | No verified caller |
| `invalid_request` | 400 | Message count, size or `max_tokens` out of bounds, `draft` limit within its thinking budget, or prompt beyond the context window |
| `request_too_large` | 413 | Needs more tokens than the bucket can ever hold |
| `alias_not_allowed` | 403 | Alias not on the route, or Claude for a department with no outside-model key (#578) |
| `policy_unavailable` | 503 | Policy lookup failed or returned a bad value |
| `rate_limited` | 429 | User or department token bucket empty, or the user's 30 questions a minute used (POL-GW-01: one per answer; a regenerated answer passes `new_question=False` and is not counted again); has `retry_after_s` |
| `user_budget_exceeded` | 429 | The LiteLLM proxy refused: the user's monthly budget is spent (#578); logged as `rate_limited` |
| `department_budget_exceeded` | 429 | The proxy refused: the department's monthly budget is spent (#578); logged as `rate_limited` |
| `overloaded` | 429 | 32 generations running, an alias at its own cap (Claude: 8), or Cortex shed load; has `retry_after_s` |
| `model_unavailable` | 503 | Circuit open (has `retry_after_s`), model server down, or an outside model (Claude) while the last request-log row failed to write: paused until a row is written again (ADR 0030) |
| `model_timeout` | 504 | Cortex deadline or the 330 s backstop passed |
| `model_bad_output` | 502 | Model answered in the wrong shape, or cut off or invalid JSON when a schema was asked |
| `model_error` | 502 | Any other model failure |

## First tasks

1. ADR 0012: Conduit as an in-process module, the switch trigger for Agent Router (>3 providers or >20 routes).
2. Spec `GatewayPort` with Madhan and Lourdu Raju.
3. Contract PR for `/admin/v1/gateway/*` with Joel. Done for the read routes (#622), below.

## Admin read API (#622)

The admin console reads the gateway only through our API, never from the LiteLLM proxy. All
routes are `GET`, need the view-dashboards permission and live in `utinix/api/gateway_admin.py`.

| Route | Screen | Comes from |
|---|---|---|
| `/admin/v1/gateway/routing` | Models & routing | `GatewayConfig` + Cortex catalogue; proxy pin when the engine is LiteLLM |
| `/admin/v1/gateway/policies` | Gateway policies | `gateway.limits` from Policy, read with `read_limits`; locked values from config |
| `/admin/v1/gateway/requests` | Request log | Vault's `GatewayRequestReader` over `gateway.gateway_request`, newest first, cursor paging |
| `/admin/v1/gateway/overview` | Overview | Request-log totals by alias and outcome, with p50/p95 latency |
| `/admin/v1/gateway/usage` | Usage, cost | Request-log totals per department, alias or day (India time) |

- **Cost** is tokens × the catalogue's price per alias, in rupees: the same price the proxy
  meters with (ADR 0033). With no price set, `cost_inr` is `null`, never a guess.
- **Who sees the log:** row-level security shows it to platform admins, budget owners and
  auditors only; any other role gets an empty answer (I-5).
- **No content:** no text, names or emails. A user is a 12-character prefix of the HMAC (I-1).
- **Not here yet:** monthly budgets (LiteLLM, #586/#587), which limit refused a call (#578),
  editing limits through a ChangeRequest (I-9), a turn id per question.

## Department keys and budgets (#578)

With `UTINIX_LITELLM_KEYS_FILE` set (engine `litellm`), each model call is sent with:

- the department's LiteLLM virtual key (its outside-model key for Claude), from the key file the
  #577 sync job writes: JSON, mode 600, re-read when it changes;
- the user's HMAC in the request's `user` field, never a name, email or raw id (I-1).

A department with no key for our models uses the proxy's default key (no budget yet). One with no
outside-model key cannot use Claude. Unset, every call uses the default key, as before. When the
proxy refuses for a spent budget (HTTP 422 `budget_exceeded`), the chat gets
`user_budget_exceeded` or `department_budget_exceeded`.

## Department teams and keys sync (#577)

`uv run utinix-litellm-sync` (in `backend/`) makes LiteLLM's teams and keys match the
departments in `identity.department`: team `dept-<code>` for our models, `dept-<code>-external`
for Claude (only the departments in the lead's `outside_departments`), and one key per team,
written to `UTINIX_LITELLM_KEYS_FILE` (mode 600), which the API reads (#578). Needs the proxy's
database (`utinix litellm db on`), the master key file and the lead's budgets file; see the
module docstring of `utinix_server/litellm_sync.py`. Run it again after any department or
budget change; a second run changes nothing.
