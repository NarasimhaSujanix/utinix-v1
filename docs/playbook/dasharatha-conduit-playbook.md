# My work, end to end: Dasharatha

**Utinix v1 · Work playbook · version 1.2 · 21 Dec 2026**

Role: **Conduit** (owner), the in-process AI gateway: the single front door every chat-model call
passes through. Team `@SujanixPvtLtd/conduit`.

Every link below is on the public GitHub repo or the office Grafana, so anyone in the office can
open it.

## At a glance

| | |
|---|---|
| **What** | A module inside the API process, not a service. It checks who is calling, applies quotas, routes to a model alias and logs the request. No LiteLLM ([ADR 0002](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0002-licence-policy.md)); the decision is [ADR 0012](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0012-conduit-in-process-gateway.md). |
| **Where** | `backend/src/utinix/conduit/`, running on Spark A, 192.168.0.127, in front of the vLLM `reason` server (aliases `reason`, `draft`, `swift`). |
| **Limits** | 32 generations at once (matches vLLM `max_num_seqs`), the rest get 429 at once · per-user and per-department token buckets · circuit breaker per model server (5 failures, 30 s) · policy cached 30 s with a 2 s deadline. |
| **Code** | About 1,500 lines of Python, standard library only, with 261 Conduit tests. On main since 15 Dec: [PR #35](https://github.com/SujanixPvtLtd/utinix-v1/pull/35), squash commit `7556d73`. Connector tool-call gate (allow/ask/deny, fail-closed) in review: [PR #292](https://github.com/SujanixPvtLtd/utinix-v1/pull/292). |
| **Monitoring** | Grafana for the office: **http://192.168.0.127:13000** (view without login). Conduit logs `conduit.request` and a span per request; gateway metrics are Stage 8. |
| **Connectors (#170)** | Tool-call gate built ([PR #292](https://github.com/SujanixPvtLtd/utinix-v1/pull/292)); token-storage decision in [ADR 0025](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0025-connector-token-storage.md) (PR #304). Vault substrate [#268](https://github.com/SujanixPvtLtd/utinix-v1/issues/268) merged. Runtime wiring waits on Weave's tool-call path. |
| **Status** | Stages 0-5 done: Conduit P0 merged and **live-verified on Spark A (22 Dec)** — the 48-concurrent load-shed gate passed (32 answered / 16 shed, MemAvailable 54.3 GiB). Two decisions open (Madhan in Stage 7, Kartick in Stage 9); Stages 6-9 next. |

## Who waits on me, and who I wait on

| Person | Layer | Between us | Status |
|---|---|---|---|
| Madhan | Weave | Weave calls `GatewayPort.stream` / `complete` and shows our error codes in the SSE `error` event | On main: `GatewayPort`, `FakeGateway`, `GatewayFailure`. Needs his OK on how Weave handles gateway errors; wiring is Stage 7 |
| Joel | Converse admin | Console pages for routes, request log and policies (`/admin/v1/gateway/*`) | Stage 6, contract first |
| Lourdu Raju | Cortex, Pulse | I call Cortex's `ChatModelPort`; I need gateway metrics in Pulse and access for a live test | Cortex ready; metrics Stage 8 |
| Rajesh | Keystone | I need `Principal` from `current_user()` | Waiting; Conduit's `Caller` Protocol stands in |
| Kartick | Policy | I read `gateway.limits` per department; values change only by four-eyes (I-9) | Waiting; numbers are Stage 9 |
| Indra | Vault | `GatewayRequestRepository` stores the request log, 180 days | Waiting; Stage 6 |
| Leads | Repo | A wall so nothing bypasses Conduit | Stage 7 |

## Stage 0 · Onboarding and spec · DONE

- **Who:** the project lead wrote the [Conduit guide](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/backend/src/utinix/conduit/README.md) (PR #8); I own the layer.
- **What it says:** routes (AD-GW-02), request log with no content (AD-GW-10), sovereign mode on and 180-day retention (AD-GW-11), a model allow-list, per-user token buckets, a cap of 32 generations, and 429 with `retry_after_s` instead of queueing into memory pressure.
- **Done when:** P0 scope and build order are clear. **Proof:** the guide on main.

## Stage 1 · First attempt and a clean restart · DONE (15 Dec)

- **Who:** me.
- **What happened:** my first five PRs (#28-#32) were built on a clone that was 17 commits behind. Meanwhile Cortex had landed its real `ChatModelPort`, typed errors and fakes, so my code was written against an API that did not exist, and some source files were never committed.
- **What I did:** closed #28-#32, deleted all six old branches, and rebuilt from current main in one PR.
- **Lessons I keep:**
    - Run `git fetch origin` before starting anything.
    - Push branches to **origin**, not my fork. CI's `trust` job skips the backend and web jobs for fork PRs, so `ci-ok` can never pass from a fork.
    - Read the neighbour's `ports.py` first, and build against their fakes.
- **Done when:** one branch, current with main. **Proof:** [PR #35](https://github.com/SujanixPvtLtd/utinix-v1/pull/35), from `feat/AD-GW-10-conduit-gateway` (deleted after the merge).

## Stage 2 · Conduit P0 core · DONE (merged in #35)

- **Who:** me, with three AI agents (limits, audit and policy, docs) working on separate files.
- **What I built:** every request is admitted in this order and denied at the first failing step. Every step fails closed.

| # | Step | Denied with |
|---|---|---|
| 1 | Verified caller from Keystone (I-2) | 401 `unauthenticated` |
| 2 | Input limits: 1-64 messages, ≤ 200k characters, `max_tokens` up to the alias cap (and above `draft`'s thinking budget), prompt within the context window | 400 `invalid_request` |
| 3 | Alias on the `general` route | 403 `alias_not_allowed` |
| 4 | `gateway.limits` from Policy, per department | 503 `policy_unavailable` |
| 5 | Tokens from the user and the department bucket, both or neither | 429 `rate_limited`, or 413 `request_too_large` if it can never fit |
| 6 | One of 32 generation permits, never queued | 429 `overloaded`, retry in 2 s |
| 7 | Circuit breaker, checked last so a denial never wastes its recovery trial | 503 `model_unavailable` |

- **Afterwards, on every path** (finished, failed, timed out, or the client left):
    - release the permit;
    - settle tokens against Cortex's real usage. If the client leaves mid-stream, charge only what was streamed, capped at the output limit, so no tokens stay reserved;
    - close the Cortex stream so vLLM stops generating;
    - write one request-log row with an HMAC of the user id and never any text (I-1).
- **Done when:** the P0 build order items for days 2-5 pass as tests. **Proof:** 217 Conduit tests. One test runs 48 requests at once: 32 are served, 16 get `429` with `retry_after_s: 2`, and no permit leaks.

## Stage 3 · Audit and fix · DONE (15 Dec)

- **Who:** me, with a fresh-context AI reviewer that had not seen the code being written. Every finding was proven with a probe before it was fixed.
- **What was found and fixed:**
    - Under FastAPI's cancellation (anyio re-cancels every `await`), a client disconnect could lose the request-log row. Bookkeeping now runs before any `await`, and the row is written by its own task.
    - A cancelled half-open trial blocked the alias for another 30 s. It now frees the slot at once.
    - A hung policy store or Vault could hang requests forever. Policy now has a 2 s deadline and the request log a 5 s one.
    - A cancelled stream could be billed above its output cap. The charge is now capped.
    - Smaller fixes:
        - a huge policy number gave 502 instead of 503;
        - a float `max_tokens` was accepted;
        - one error was logged twice;
        - the fake accepted a blank user id.
- **Then the Cortex-side review on PR #35 by Lourdu Raju, all fixed:**
    - A cut-off or invalid JSON answer to a schema request came back as `ok`. It is now `bad_output`, and the caller never gets a `Finished` for it.
    - `draft` with `max_tokens` ≤ 2,048 (its thinking budget) and prompts beyond the 32,768-token context surfaced as 502. Both are now a 400 at admission, with Cortex's limits pinned to the catalogue by tests.
    - vLLM sends no `Retry-After`, so "retry in N s" was missing. It now falls back to 2 s.
    - The breaker is per model server, not per alias, and `overloaded` no longer resets its count.
    - Hindi and other non-ASCII text counts 1 character per token, so it is no longer under-reserved.
    - Errors cross the Weave wall structurally (`GatewayFailure`). This needs Madhan's OK (Stage 4).
- **Done when:** every finding has a fix and a regression test. **Proof:** each regression test fails when its fix is reverted (mutation check); CI green, merged in #35.

## Stage 4 · Review and merge · DONE (15 Dec)

- **Who:** Lourdu Raju reviewed the Conduit and Cortex boundary (8 comments, all fixed and answered inline), then merged [PR #35](https://github.com/SujanixPvtLtd/utinix-v1/pull/35) into main as `7556d73`.
- **Carried forward:** two points from the review need a person, not code:
    - Madhan's OK on how Weave receives gateway errors (first step of Stage 7).
    - Policy's decision on callers without a department (Stage 9).
- **Done when:** Conduit is on main and CI is green there. **Proof:** `7556d73` on main, 244 Conduit tests passing; my fork's main is in sync.

## Stage 5 · Live smoke test on Spark A · DONE (22 Dec)

**Live chat path (21 Dec, signed in as the `hr-commercial` test user):** a real question returned a **grounded answer with a verified citation** (`model_alias=reason`, `outcome=answered`); three sequential questions all dispatched (permit released + tokens settled between them); edge checks fail-closed (over-long/empty → `400`, no session → `401`, missing CSRF → `403`).

**Isolated + load run on Spark A (22 Dec, Lourdu Raju, real Cortex client):**

- **A — Gateway→Cortex:** permit released on normal completion *and* on mid-stream cancel; tokens settled every time (e.g. reserved 221 → actual 22, refunded 199); a tight bucket refunds correctly; an over-budget request is denied (`RequestTooLarge`) with **no permit taken**.
- **B — 48-concurrent (the P0 gate):** **32 answered, 16 × `429 overloaded`**, MemAvailable stayed **54.3 GiB** (floor 30), instant recovery. ✅
- **C — `conduit.request` span:** content-free — alias / outcome / token-counts + hashed `user_hmac` + department, **no message text** (I-1), exporting via OTel → Tempo.

**One loose end:** viewing the span waterfall in Grafana/Tempo needs a signed-in Grafana session (anonymous access is Viewer-only, can't open Explore). The span's content-freedom is already confirmed from its fields; the visual is nice-to-have.

- **Who:** me, with Lourdu Raju's OK. Spark A is the serving box, so I send a few small requests, not load.
- **What I do:**
    - **Tunnel, no change on the Spark.** The model server and the OTel collector listen only on 127.0.0.1, which is correct; never open them to the LAN.

        ```bash
        ssh -N -L 18000:127.0.0.1:18000 -L 14318:127.0.0.1:14318 <me>@192.168.0.127
        ```

    - Set `UTINIX_CORTEX_URL_REASON=http://127.0.0.1:18000` and `UTINIX_OTLP_ENDPOINT=http://127.0.0.1:14318`. Then run the real `Gateway` with the real Cortex client: 2-3 `swift` calls, one cancelled mid-stream, one with a too-small bucket.
    - Find the `conduit.request` span in Grafana → Explore → Tempo, and confirm the log line has no text.
    - The **48-concurrent load-shed run** happens only in a quiet window that Raju agrees to. It is the P0 "done" check: excess requests get 429 and MemAvailable stays ≥ 30 GiB.
- **Done when:** live answers flow through Conduit, the span shows in Grafana, and the load-shed run passes with memory above the floor.

## Stage 6 · Request log in Vault, admin endpoints · NEXT (2-3 days)

- **Who:** me with Indra (storage) and Joel (console). Contract first.
- **What I do:**
    - **Vault:** a `GatewayRequestRepository` that implements my `GatewayRequestSink`. Every column carries a privacy class (`user_hmac` is `PER`; the rest `ORG` or `AUD`), with 180-day retention. Indra writes or reviews the migration.
    - **Contract:** `/admin/v1/gateway/routes` (read-only), `/admin/v1/gateway/log` (paged, filtered by alias, outcome and date, never content) and `/admin/v1/gateway/policies` (sovereign mode and retention shown as locked). These go in `contracts/openapi/admin.yaml` first; then regenerate the client.
- **Done when:** the console shows real request-log rows with no text, and admin routes need an admin role.

## Stage 7 · Every answer goes through Conduit · NEXT

- **Who:** me with Madhan (Weave) and the leads (walls).
- **What I do:**
    - **First, Madhan's OK** on gateway errors: Weave mirrors the `GatewayFailure` Protocol in its own ports, or, as the fallback, the error types move to `utinix.contracts` with the leads ([ADR 0012](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0012-conduit-in-process-gateway.md), "Errors across the layer wall").
    - **Wiring:** the API builds `Gateway` once: `GatewayConfig.from_env` (needs `UTINIX_CONDUIT_HMAC_KEY`, 32+ bytes hex, kept on the Spark, never in the repo), plus the Cortex client, Policy and the Vault sink. Weave receives it as `GatewayPort`, and `Gateway.flush()` runs at shutdown.
    - **Errors:** the API maps each `GatewayError` to its HTTP status, and Weave sends `sse_error()` as the SSE `error` event, so the UI shows "busy, retry in N s".
    - **Wall:** an import-linter contract so Weave cannot reach Cortex's chat client directly. The README's "import-linter keeps it that way" then becomes true.
- **Done when:** a chat answer on the dev API appears in the request log, and CI fails if anyone bypasses Conduit.

## Stage 8 · Gateway metrics and dashboard · NEXT

- **Who:** me with Lourdu Raju and Indra (metrics live in Pulse's code).
- **What I do:**
    - **Metrics:** requests by alias and outcome; generations in flight out of 32; circuit state per server; reserved versus charged tokens.
    - **Dashboard:** a Gateway panel in Grafana.
    - **Alerts:** 429s above an agreed share for 10 minutes; any circuit open; token drift above 15% for a week (the [ADR 0012](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0012-conduit-in-process-gateway.md) trigger to revisit the estimator).
- **Done when:** someone in the office can see on Grafana, without asking me, why a user got "busy".

## Stage 9 · Real limits through four-eyes · NEXT

- **Who:** me with Kartick (Policy) and the department heads.
- **What I do:**
    - Propose `gateway.limits` per department: user and department tokens per minute and burst size. One rule is fixed: a user's burst must hold one `draft` (prompt plus 8,192 output tokens), or every draft is refused as `request_too_large`.
    - Start generous, then lower using Stage 8 data. Every change goes through an approved ChangeRequest (I-9).
    - Decide whether callers without a department keep sharing one `department:unassigned` bucket. Today one heavy user there can slow the others; the options are to skip the department bucket for them or to key it per user ([ADR 0012](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0012-conduit-in-process-gateway.md), open decision).
- **Done when:** the limits are in Policy and approved, the unassigned-bucket decision is recorded in ADR 0012, and no department is throttled in normal use.

## Stage 10 · P1 and the switch triggers · LATER

- **Who:** me, with the owner named in each item.
- **What I do** when a trigger from ADR 0012 fires:
    - **More than one API process:** move the buckets and the permit count to a shared store with an atomic check-and-debit and a fail-closed posture.
    - **More than 3 providers or 20 routes:** revisit a separate router.
    - **When Lens needs it:** put `embed` and `rerank` behind Conduit too.
    - **With Raju's priority scheduling:** send cited answers ahead of drafts.
    - **When the business asks:** monthly department budgets.

## Commands

Run from `backend/`. On Windows, run the steps one by one, because `make` needs bash.

```bash
uv sync --locked                                   # venv from the lockfile
uv run ruff check . && uv run ruff format --check . # lint + format
uv run pyright                                     # strict types (0 errors)
uv run lint-imports                                # module walls (5 kept)
uv run pytest tests/unit/conduit -q                # Conduit only (217 tests, < 1 s)
uv run pytest -m "not integration and not leak"    # everything CI runs
uv run pytest tests/unit/conduit -k load_shed -v   # the 48-concurrent check
make ci                                            # all of the above (Linux / Spark)
```

Render this playbook to PDF (needs `markdown` and Chrome):
`python3 docs/playbook/render.py docs/playbook/dasharatha-conduit-playbook.md`

## Links (all public)

| What | Link |
|---|---|
| Repository | https://github.com/SujanixPvtLtd/utinix-v1 |
| Merged PR (Conduit P0) | https://github.com/SujanixPvtLtd/utinix-v1/pull/35 |
| This playbook (Markdown / PDF) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/dasharatha-conduit-playbook.md · [PDF](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/dasharatha-conduit-playbook.pdf) |
| Conduit guide and design | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/backend/src/utinix/conduit/README.md |
| ADR 0012 (Conduit) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0012-conduit-in-process-gateway.md |
| Cortex guide | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/backend/src/utinix/cortex/README.md |
| Pulse runbook | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/pulse/README.md |
| SSE event contract | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/contracts/sse/events.schema.json |
| Grafana (office LAN) | http://192.168.0.127:13000 |
| Raju's playbook (the model for this one) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/lourdu-raju-e2e-playbook.md |

## Research sources (15 Dec 2026)

- Reserve, then settle tokens; refund on cancel: [nexgismo](https://www.nexgismo.com/blog/llm-token-rate-limiting-reserve-reconcile-nodejs) · [MLflow on token drift](https://mlflow.org/articles/rate-limiting-llm/)
- Admission must fail closed and cost less than the work it guards: [dev.to](https://dev.to/aiio_6471/token-buckets-do-not-belong-on-free-inference-2fhe)
- Concurrency-limiter leaks and lost wake-ups: [SGLang PR #31907](https://github.com/sgl-project/sglang/pull/31907)
- Shared-state gateway outage (Cloudflare, June 2025): [Arize comparison](https://arize.com/resources/best-llm-gateways-comparison/)

Uncertain points, marked so nobody treats them as settled:

- The 15% drift threshold is one source's rule of thumb, not a standard.
- The token estimate (3 characters per token) has not been checked against the real tokenizer; Stage 8 measures it.
- The anyio cancellation fix is proven in tests, not yet under live FastAPI traffic (Stage 5).
- The department limit numbers are not agreed yet (Stage 9).
