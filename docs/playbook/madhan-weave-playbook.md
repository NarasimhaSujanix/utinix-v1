# My work, end to end: Madhan

**Utinix v1 · Work playbook · version 2.2 · 17 Dec 2026**

Role: **Weave** (owner), the answer engine and HTTP/SSE surface: the layer that turns a chat
message into a verified answer or a typed refusal, one event at a time. Team
`@SujanixPvtLtd/weave`. Also owns `api/`, `agents/`, `notify/`, co-owns `contracts/openapi` and
`contracts/sse`.

Every link below is on the public GitHub repo or the office Grafana, so anyone in the office can
open it.

## At a glance

| | |
|---|---|
| **What** | One answer: classify the question, pull evidence, ask the model, verify every citation is in the evidence, stream the answer as 12 typed SSE events. No verified quote means a typed refusal, never a guess (invariant **I-4**). The gate ADR is [ADR 0018](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0018-weave-event-contract.md). |
| **Where** | `backend/src/utinix/weave/` (FSM), `backend/src/utinix/api/` (SSE surface + wiring to Conduit/Cortex/Vault), `backend/src/utinix_server/` (process start-up outside the walled package). Runs on Spark A. |
| **Shape** | One async generator, `run_chat_answer(request, ports) -> AsyncIterator[WeaveEvent]`. Ports: `LaneClassifier`, `Retriever`, `Generator`, `QuoteVerifier`, `Clock`. State machine: CLASSIFY → RETRIEVE → SUFFICIENCY (POL-KN-04, 0.45) → GENERATE → PARSE → VERIFY → one REGENERATE on verify fail → FINAL. |
| **Events** | 12-event SSE union, authored in `contracts/sse/events.schema.json`: `message.started/completed/stopped`, `error`, `thinking.delta`, `text.delta`, `block`, `citation`, `tool.started/finished`, `research.step`, `heartbeat`. Citations are buffered until `verify.ok`; dropped on fail (I-4). |
| **Code** | WK1 (#37) + dev chat path (#55) + G1 audit events (#63) are on main. 65+ Weave unit tests, 484 unit/contract passing, 116 integration passing. |
| **Status** | Weave CH-32 chat-answer path is live on Spark A: English + Hindi answers in 1.5–3.5 s, permission filtering in SQL working, zero question text in logs, and every answer now audited to `utinix_audit` (#63, merged 17 Dec). Next up: **G2 chat persistence** — unblocked by Vault's Chat/Message ports + Postgres repositories (#57/#58, merged 17 Dec) — then G3 collections. |

## Who waits on me, and who I wait on

| Person | Layer | Between us | Status |
|---|---|---|---|
| Ajith | Converse chat | Weave offers `POST /api/v1/chats/{chat_id}/messages` + the 12-event SSE stream; Ajith renders citations and will handle `Last-Event-ID` reconnect when WK4 ships | Contract live on main; reconnect lands with `weave_message_event` (WK4). His SPA scaffold (#64) merged 17 Dec **after** my changes-requested review: the contract now keeps `postChatMessage`/`NewMessage` alongside the planned `SendMessage` (comment in `chat.yaml`: replaces when backend and route change together), and the mock SSE stream emits schema-conformant events. Still open on my side: review `04-chat-api-inventory.md` against the P0 backend. |
| Dasharatha | Conduit | Weave calls `GatewayPort.stream` / `complete` through `api/wiring.py`; I turn `GatewayFailure` into an SSE `error` event | Live on main (P0 gateway, #35) |
| Indra | Vault | `RetrievalPort.retrieve(principal, text, as_of)` returns evidence chunks the user is allowed to see (I-5). `AuditRepository.record` is where my audit events go | Live: KN-17 pgvector retrieval (#18-#22), `utinix_audit` hash-chained DB (#50-#52), conversation schema (#45). Weave calls it via the `VaultAuditSink` adapter (#63, merged). Chat/Message ports (#57, `MaskedText`-only) + Postgres repositories (#58, RLS via `set_request_context`, `add_reply` writes message+citations in one transaction) merged 17 Dec — **G2 unblocked**. |
| Narashimha | Lens | rerank + pack; scores feed POL-KN-04 (0.45 sufficiency gate) | Ready behind the Lens port. Ingestion worker landed 17 Dec (#62, LN-01…LN-10: detect, extract, mask, chunk, embed, store) — feeds Vault retrieval. |
| Lourdu Raju | Cortex | `ChatModelPort.stream/complete`, structured output with xgrammar, tokeniser-aware limits. Also landed the Weave chat wiring in #55 under this hat | Ready; I consume it through Conduit |
| Kartick | Shield + Proof | `shield.check_input/output`, `shield.mask`; Proof is my eval harness partner | Masking at ingress ready; eval runtime is WK5 |
| Rajesh | Keystone | `keystone.current_user()` gives me `Principal`; identity never comes from the request body (I-2) | Stub today: `api/dev_identity.py` returns a fixed dev principal when `UTINIX_DEV_IDENTITY=1`. Real Keystone replaces it; shape stays the same. |
| Joel | Converse admin | Admin endpoints for collections, documents, gate, request log | Mocked console live (#53); review follow-ups tracked in issue #54 (I-7 disconnect mock, I-9, I-11, mock gating); real admin handlers after thread persistence + audit |

## Stage 0 · Spec and design · DONE (15 Dec)

- **What I did:** read the three product PDFs, the Weave README's P0 scope, and the SSE schema.
  Picked the top-1% scope with the user: one async FSM, Pydantic strict, structured output,
  buffer-then-commit citations, deterministic verifier, Clock port for replay, phased delivery.
- **Written up:** the [design doc](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/superpowers/specs/2026-12-15-weave-top-1-percent-design.md)
  (~700 lines) and the [WK1 plan](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/superpowers/plans/2026-12-15-weave-wk1-async-fsm.md)
  (9 tasks).

## Stage 1 · WK1, async FSM and streaming contract · DONE (15 Dec, on main)

- **Who:** me, inline, task by task; one fresh-context review from Lourdu Raju at the end.
- **What landed:** Pydantic v2 + stdlib asyncio FSM yielding the 12-event union through a
  typed `EventEmitter`, Clock port, NFC/curly-quote/dash/whitespace normalisation in the
  verifier, async `LaneClassifier`/`Retriever`/`Generator`/`QuoteVerifier` ports and fakes,
  one-regenerate loop on verify fail, ADR 0018 for the event contract.
- **Review:** 9 inline comments from Lourdu Raju (7 Fix-before-merge + 2 Minor) all addressed
  in `bc18213` with regression tests (see commit history on `7b07c12`).
- **Proof:** merged as [PR #37](https://github.com/SujanixPvtLtd/utinix-v1/pull/37) → `7b07c12`.
  50 Weave unit tests pass in < 0.3 s.

## Stage 2 · Review and merge · DONE (15 Dec)

- Covered inside PR #37. Review focus list all have regression tests on main:
  cancellation re-raises without yielding; regenerate-fail emits no citation; score=None is
  fail-closed; NBSP + curly-quote survive to the citation wire; `seq` monotonic across
  overlapping awaits; out-of-scope lane short-circuits retrieval (never calls Vault).

## Stage 3 · `api.chat`: the composition root and the SSE surface · DONE (15 Dec, on main)

> **Where I was:** when I picked this up on 16 Dec it was already shipped. I landed it in another
> session yesterday under the Lourdu Raju hat as [PR #55](https://github.com/SujanixPvtLtd/utinix-v1/pull/55)
> (merged `712cff7`). Noting it here so this playbook stays true to main.

- **What shipped (#55):**
  - `POST /api/v1/chats/{chat_id}/messages` as a Starlette `StreamingResponse` emitting the
    12-event SSE union; `X-Accel-Buffering: no`, `Cache-Control: no-store`.
  - `api/wiring.py` wires the real `WeavePorts` over Conduit (gateway), Cortex (model) and
    Vault (permissioned retrieval, KN-17 with pgvector). The answer schema admits only this
    request's source labels.
  - `api/dev_identity.py`: fixed dev principal (`UTINIX_DEV_IDENTITY=1` gates it) until
    Keystone lands. I-2 holds: the principal comes from server config, never from the request.
  - `utinix_server/` package: process start-up outside the walled `utinix` package. The only
    place that builds the Vault engine and the Cortex client. All 6 import-linter walls kept.
  - `cli/dev_chat.py` + `utinix chat up|db|seed|ask`: a local pgvector database, synthetic
    sample documents, terminal asking.
- **Live on Spark A:** English + Hindi questions answered with verified citations in 1.5–3.5 s;
  a question no document covers refused as `not_found`; an HR document hidden from a non-HR
  user; no question text in the logs.
- **Gates when it merged:** pyright 0 errors, unit+contract 484 passed, integration 116 passed,
  15 new chat SSE tests. See PR #55 for the full summary.

## Stage 4 · Live smoke on Spark A · DONE (15 Dec, inside #55)

- The four smokes the playbook used to list are now the "Live on the Spark" section of PR #55.
- **Still open:** a `thinking.delta` smoke and a `Last-Event-ID` reconnect smoke — those arrive
  with the agent loop (Stage 7) and the reconnect buffer (WK4) respectively.

## Known gaps on main · the real next tasks

PR #55 lists five known gaps for the chat path; this is the backlog to burn down before the
admin console (Stage 5+) can turn on. Pick one per branch, ≤ 400 lines each.

| # | Gap | Where it lives | Rough shape |
|---|---|---|---|
| ~~G1~~ | **No audit events are written.** Every chat answer must land in `utinix_audit` (I-11 CERT-In, 180-day logs). | Weave + api.chat; Vault's `AuditRepository.record` already exists | **DONE — PR #63 merged 17 Dec** (`d7f2a6c`, `size/large-ok` from the lead). `AuditSink` port + `VaultAuditSink` adapter; every answer run writes started/answered/refused rows. |
| **G2** | **Chats are not persisted.** Vault's conversation schema (#45) is there but Weave doesn't write to it. | Weave + api.chat; Vault's Chat/Message ports (#57) + Postgres repositories (#58) **merged 17 Dec** | **NEXT TASK.** Write (chat_id, message_id, principal_hash) + the final outcome per run; never store the text (I-1). My review comments on #57/#58 (citation shape vs SSE events, refusal persistence with `refusal_type`, audit-vs-message ordering) should be checked against what actually merged. |
| G3 | **Collections are not filtered.** `ChatAnswerRequest.collections` is accepted but not passed through the wiring in #55. | api/wiring.py | 10–20 lines; plumbing + one test. |
| G4 | **`input_tokens` is always 0.** Conduit's per-call usage is not read back. | api/wiring.py + the `message.completed` usage dict | Ask Dasharatha for the right accessor; 30 lines. |
| G5 | **Titles come from the dev seed manifest** instead of Vault's `search_chunks` provenance. | Vault (Indra) + api/wiring.py once his field is on the return type | Blocked on Indra's migration; raise it next standup. |

## Stage 5A · G1 audit events · DONE (PR #63, merged 17 Dec as `d7f2a6c`)

- **Who:** me, with Indra confirming the `AuditEvent` codes we use.
- **What landed (commits `69358e6` + format fix `6c326dd`, merged `d7f2a6c` with `size/large-ok`):**
  - `AuditSink` port in `utinix.weave.ports` (`record_started` / `record_answered` /
    `record_refused`) + `FakeAuditSink` and `NoopAuditSink` — keeps Weave's module wall.
  - `WeavePorts.audit` required; `ChatAnswerRequest.actor_hmac` carries Keystone's
    URL-safe HMAC opaque (I-1, I-2).
  - FSM emits at three transitions, including five refusal sites (`PortFailure` with a
    known type counts as refused).
  - `api/wiring.py` builds `VaultAuditSink` → `AuditRepository.record` with codes-only
    `details` (the DB rejects prose, build-time gate). A repo failure is logged and
    swallowed so an audit outage never aborts the stream — documented P0 trade-off.
  - `api/chat.py` passes `message_id` as the Vault `object_id` so the row ties back to
    the SSE stream.
  - Tests: 6 FSM audit tests + 4 adapter tests; 471 unit tests pass; ruff, pyright
    strict, lint-imports (6/6 walls) green.
- **How it merged:** Lourdu Raju applied `size/large-ok` (948 countable lines vs the 400
  limit; the playbook doc update was 352 of them) and merged 17 Dec 11:07.
- **Follow-up:** confirm on Spark A that a live answer run writes the three `utinix_audit`
  rows (started → answered/refused) — the integration-level check against the real audit
  DB.

## Stage 5B · G2 chat persistence · NEXT (unblocked — #57/#58 merged 17 Dec)

- Vault's Chat/Message ports (#57, `MaskedText`-only, with a fake) and the Postgres
  repositories (#58, RLS via `set_request_context`, `add_reply` writes message +
  citations in one transaction) are on main. My Weave-side review comments (citation
  shape vs the SSE `citation` event, refusal persistence with `refusal_type`,
  audit-vs-message ordering) — check what survived the merge before building on them.
- Write the chat row on first message, the message row per run; never the text.
- One PR, ≤ 400 lines. G1 is merged, so this is unblocked.

## Review duty · Converse chat scaffold (PR #64) · REVIEWED, MERGED 17 DEC

- **What happened:** Ajith raised the Aurora-based chat SPA scaffold (#64, +20,778
  lines, 284 files). Reviewed 16 Dec: **request changes** posted (review
  `pullrequestreview-6369910075`, 7 inline comments). Ajith addressed the findings and
  Lourdu Raju merged it 17 Dec 10:52 with `size/large-ok`.
- **The two blockers, resolved in the merged version:**
  1. Contract: `chat.yaml` now keeps `postChatMessage`/`NewMessage` (what the P0 backend
     serves) **and** adds the planned `SendMessage` with an explicit comment that it
     replaces `NewMessage` only when the backend and route change together. The
     contracts-first regression is fixed.
  2. Mock SSE stream: now emits schema-conformant events (`tool.finished`, no
     `tool.result`/`block.appended`/standalone `usage`).
- **Also fixed before merge:** `:regenerate` → `:retry`, `handle` converted to `useRef`,
  `ConversationPage` re-render loop reworked, `AuthProvider` uses the `Me` shape.
- **Still open (mine):** review `docs/plans/04-chat-api-inventory.md` against the P0
  backend; the zero-tests and DoD-checklist findings stand (no test files landed) —
  raise with Ajith/lead if the scaffold surfaces get real backends without tests;
  issue #54's mock-gating asks (repo-wide `dist/` CI check) still apply to this app.

## Stage 5C · reconnect buffer + feedback + thread list · AFTER WK4 Vault tables

- **Vault (Indra):** `weave_message_event` (5-min TTL replay buffer) and `weave_workflow_step`
  (append only, UNIQUE(workflow_id, step_key), 180-day retention for CERT-In).
- **api.chat:** `GET /api/v1/chat/messages/{id}/stream` replays from `Last-Event-ID` using the
  buffer. Until then the endpoint returns 409 `message_closed`.
- **api.chat:** `POST /api/v1/chat/messages/{id}/feedback` (thumbs + reason, never text,
  private class `PER`, 180-day retention).
- **api.chat:** `GET /api/v1/chat/threads` + `GET /api/v1/chat/threads/{id}` (paged, owner-only).

## Stage 6 · Eval harness and the first golden set · LATER

- **Who:** me with Kartick (Proof runtime), using Lourdu Raju's deterministic Cortex replays.
- **What I do:** split evals so a model-opinion call never blocks a merge.
  - **In Weave (deterministic):** citation-validity (100% required on P0), refusal-type accuracy
    (≥ 90%), false-refusal rate (track, target < 10%).
  - **In `proof_runtime` (judged):** faithfulness and answer-relevancy; disagreement with human
    labels uses Cohen's κ ≥ 0.6 before a judge's score counts.
  - **Golden set:** JSONL, at least 20% in a refusal stratum (`not_found`, `not_permitted`,
    `out_of_scope`). EX-01 (C-17/2025) and EX-07 ride the cassette so verify behaviour is
    reproducible.

## Stage 7 · Agent loop (CH-* L2) · LATER

- **What I do:** keep the same FSM shape; add the agent states (CLASSIFY → PLAN → ACT → OBSERVE
  → FINAL) and the GUARD side-channel.
  - **RunBudget:** steps, deadline, INR cost, records touched.
  - **KillSwitch:** POL-AG-07, 10-minute auto-revert; four-eyes approval keeps a run live.
  - **Tool registry:** hash-pinned, with the POL-AG-04 never-list enforced at registration.
  - The agent's `run_id` is the SSE `message_id`, so one connection = one agent run.

## Stage 8 · Durable workflow and approvals · LATER

- `WorkflowStore` backed by `weave_workflow_step`; `claim` uses `FOR UPDATE SKIP LOCKED`.
- Scheduler on a Postgres advisory lock.
- Approval checkpoint: the workflow row moves to `awaiting_approval`, the connection closes,
  resume runs through `load_history` when approval lands. No 72-hour `await`.
- `OutboxPublisher` for every external side effect so a crashed run doesn't send a message
  twice (I-8).

## Commands

Run from `backend/`. On Windows, run the steps one by one, because `make` needs bash.

```bash
uv sync --locked                                    # venv from the lockfile
uv run ruff check . && uv run ruff format --check . # lint + format
uv run pyright                                      # strict types (0 errors)
uv run lint-imports                                 # module walls (5 kept on main)
uv run pytest tests/unit -q                         # full backend unit suite
uv run pytest tests/unit/test_weave*.py tests/unit/test_api_chat.py -q  # Weave + api.chat
make ci                                             # all of the above (Linux / Spark)
```

Local dev chat (needs Docker for pgvector):

```bash
cli/utinix chat up      # bring up pgvector
cli/utinix chat db      # migrate
cli/utinix chat seed    # synthetic documents
cli/utinix chat ask "What is maternity leave?"
```

Render this playbook to PDF (needs `markdown` and Chrome):
`python3 docs/playbook/render.py docs/playbook/madhan-weave-playbook.md`

## Links (all public)

| What | Link |
|---|---|
| Repository | https://github.com/SujanixPvtLtd/utinix-v1 |
| WK1 FSM PR (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/37 |
| Dev chat path PR (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/55 |
| G1 audit PR (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/63 |
| Chat scaffold PR (reviewed; merged after fixes) | https://github.com/SujanixPvtLtd/utinix-v1/pull/64 |
| Vault Chat/Message ports (G2 dependency) | https://github.com/SujanixPvtLtd/utinix-v1/pull/57 |
| Vault Postgres chat repositories (G2 dependency) | https://github.com/SujanixPvtLtd/utinix-v1/pull/58 |
| Admin follow-ups issue | https://github.com/SujanixPvtLtd/utinix-v1/issues/54 |
| This playbook | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/madhan-weave-playbook.md |
| Weave README | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/backend/src/utinix/weave/README.md |
| Top-1% design doc | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/superpowers/specs/2026-12-15-weave-top-1-percent-design.md |
| WK1 plan | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/superpowers/plans/2026-12-15-weave-wk1-async-fsm.md |
| ADR 0018 (Weave event contract) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0018-weave-event-contract.md |
| SSE event contract | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/contracts/sse/events.schema.json |
| Conduit guide | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/backend/src/utinix/conduit/README.md |
| Dasharatha's playbook (Conduit) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/dasharatha-conduit-playbook.md |
| Lourdu Raju's playbook (Cortex / Forge / Pulse) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/lourdu-raju-e2e-playbook.md |
| User chat prototype | https://utinix-chat.d1zlpgcwo4q6sg.amplifyapp.com/ |
| Admin console prototype | https://utinixadmin.netlify.app/ |
| Grafana (office LAN) | http://192.168.0.127:13000 |

## Uncertain points, marked so nobody treats them as settled

- **`thinking.delta` in P0:** the event is in the SSE schema; not yet wired on the wire. Open
  for the design doc §9.
- **Approver pool for ActionRequest** (Stage 8): one pool or per-department? Open for Kartick +
  the leads.
- **HMAC `SECRET` rotation** for user-id correlation across spans (telemetry only): no owner for
  rotation yet.
- **`weave_workflow_step` retention:** 180 days for CERT-In; I-11 says "logs in India". Storage
  class in Vault (plain table vs. partitioned by month) is Indra's call.
- **Score threshold 0.45** (POL-KN-04): plan default, not measured on the real rerank. Stage 6
  tunes it on the golden set, through a four-eyes ChangeRequest (I-9).
- **Keystone replacement for `api/dev_identity.py`:** waiting on Rajesh. The shape stays — a
  frozen `Principal` with `user_hash`, `groups`, `collections` — so swapping is a one-liner in
  the wiring.
