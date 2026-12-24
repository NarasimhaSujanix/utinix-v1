# My work, end to end: Madhan

**Utinix v1 · Work playbook · version 2.5 · 23 Dec 2026**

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
| **Code** | WK1 (#37), dev chat path (#55), G1 audit (#63), real chat-SPA body (#72), audit sink wired in the real server (#73/#145), SSE clean on mid-stream port failure (#74/#190), marker-vs-ref check (#78/#181), G2 chats stored and reopened (#200, CH-17/18/19/35), prior-turn context to the Generator (#197), general chat without refusal (#204, ADR 0021), follow-up memory (#227, ADR 0022) and its uncited-rewrite fix (#232). 1187 unit tests passing locally on Windows. |
| **Status** | Weave CH-32 is live on Spark A end-to-end: the chat SPA writes to the real `POST /messages` behind `VITE_REAL_CHAT` (#189), each answer's citations open the quoted span (#210), chats persist and reopen (#200), each new turn carries the earlier turns as context (#197), greetings and general questions answer rather than refuse (#204, ADR 0021), and a follow-up like "what about X?" is rewritten into a standalone question using the chat's prior answers (#227, ADR 0022) without picking up the garbled-rewrite "no uncited rule" trap (#232). **Five Weave-hygiene PRs merged 21 Dec:** #286 real token usage, #287 as-of in IST, #288 pin answer to question's script, #289 broader verifier normalisation and dropping dangling invalid quotes, #290 export a transcript as markdown. **23 Dec merge wave (see Stage 5F):** attachment-ingestion stack #293–#297, four-eyes services #416, share-chat #417/#425, Shield helpline/redact fix #478. Two follow-ups open: #480 (lens UTF-8 cut), #481 (shield scan bypass). Next: G3 collections, Spark-A live-check of the G1 three-row audit write, Stage 5E Phase 3 admin writes (now unblocked by #416). |

## Who waits on me, and who I wait on

| Person | Layer | Between us | Status |
|---|---|---|---|
| Ajith | Converse chat | Weave offers `POST /api/v1/chats/{chat_id}/messages` + the 12-event SSE stream; Ajith renders citations and will handle `Last-Event-ID` reconnect when WK4 ships | Live on main end-to-end: his SPA now sends to the real endpoint behind `VITE_REAL_CHAT` (#189), citations open the quoted span (#210), the conversation is persisted and reopened (#200), stop-before-abort is in flight (#272). Reconnect still lands with `weave_message_event` (WK4). |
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

PR #55 listed five known gaps for the chat path. As of 21 Dec three are closed and one is
in flight. Pick one per branch, ≤ 400 lines each.

| # | Gap | Where it lives | Status |
|---|---|---|---|
| ~~G1~~ | **No audit events are written.** Every chat answer must land in `utinix_audit` (I-11 CERT-In, 180-day logs). | Weave + api.chat; Vault's `AuditRepository.record` already exists | **DONE — PR #63 merged 17 Dec** (`d7f2a6c`, `size/large-ok`). Real-server wiring and file-backed HMAC key followed in **#73/#145** (18 Dec). |
| ~~G2~~ | **Chats are not persisted.** Vault's conversation schema (#45) is there but Weave doesn't write to it. | Weave + api.chat; Vault's Chat/Message ports (#57) + Postgres repositories (#58) | **DONE 18 Dec** — chats are stored and reopened under server-created ids (**#200**, CH-17/18/19/35); each new turn now carries the earlier turns as context (**#197**); follow-up questions are rewritten into standalone form from the chat's prior answers (**#227**, ADR 0022), with the uncited-rewrite trap fixed in **#232**. |
| G3 | **Collections are not filtered.** `ChatAnswerRequest.collections` is accepted but not passed through the wiring in #55. | api/wiring.py | Still open. 10–20 lines; plumbing + one test. |
| ~~G4~~ | **`input_tokens` is always 0.** Conduit's per-call usage is not read back. | api/wiring.py + the `message.completed` usage dict | **In flight: PR #286** (fix/weave-80-usage-tokens) adds a `UsageTracker` shared across classifier/rewriter/generator/general and reports totals on `message.completed`. CI green, awaiting review. |
| G5 | **Titles come from the dev seed manifest** instead of Vault's `search_chunks` provenance. | Vault (Indra) + api/wiring.py once his field is on the return type | Still open. Blocked on Indra's migration; raise it next standup. |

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

## Stage 5B · G2 chat persistence + follow-up memory · DONE (18 Dec)

- **#200** (`fcef5d6`, CH-17/18/19/35) stored and reopened chats under server-created ids.
  Chat row on first message, message row per run, text written as `MaskedText` only (I-1).
- **#197** (`bc8579e`) gave the Generator the chat's earlier answered turns, so each turn
  sees the thread so far without storing raw prose.
- **#204** (`4a92ea5`, ADR 0021) made the General lane answer greetings and small talk
  instead of refusing them.
- **#227** (`3e9dcca`, ADR 0022) rewrote a follow-up like "what about X?" into a
  standalone question using the chat's prior answers, before retrieval.
- **#232** (`f8e7176`) closed the uncited-rewrite trap: a garbled rewrite no longer makes
  the cite-or-refuse rule fire on a well-formed answer.
- **#78/#181** (`da315f2`) hardened verify: every `[n]` marker in the body must point at a
  ref the schema admits, otherwise it is unverifiable → refuse.
- **#74/#190** (`1298255`) kept the SSE stream clean when a port fails after
  `message.started`: one `error` event, never a half-committed citation.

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

## Stage 5D · Hygiene PRs in flight (21 Dec) · ALL CI GREEN, AWAITING REVIEW

Five small, independently-rebasable PRs off `main`. Each is ≤ 400 lines, runs `make ci`
locally and passes the same checks in CI (7/7). Rebased 21 Dec onto `main` after Vault's
ToolPolicyStore series; no textual conflicts with `main`.

| PR | Issue | What it does |
|---|---|---|
| **#286** `fix/weave-80-usage-tokens` | #80 | `UsageTracker` dataclass shared across classifier/rewriter/generator/general; FSM reports real `prompt_tokens`/`completion_tokens` totals on `message.completed` instead of the always-zero placeholder. Closes G4. |
| **#287** `fix/weave-79-ist-dates` | #79 | `as_of` and `effective_from` are read in Asia/Kolkata, not UTC: a bare date becomes end-of-day IST; an invalid calendar date returns `as_of_invalid` instead of answering as-of-now; `effective_from` rules take force at 00:00 IST (not 05:30 IST). |
| **#288** `fix/weave-76-answer-language` | #76 | Script-based `detect_language` for the question (hi/ta/te/kn/ml/bn/gu/or/pa/en); the wiring pins the generator's JSON-schema `language` to the question's code and the system prompt names the language, so a Hindi question never gets an English body. One regenerate on mismatch; refuse if the second try still mismatches. |
| **#289** `fix/weave-77-verifier-normalisation` | #77 | Nine-pass `normalize_for_verify` (NFKC, Cf/ZWJ/soft-hyphen strip, markdown emphasis + list-marker strip, curly-quote/dash fold, danda → `.`, trailing punctuation, casefold). FSM drops an invalid citation the body never cites, regenerates when a body `[n]` is invalid. New `fold_char` for per-char span rewrites. |
| **#290** `feat/weave-164-export-markdown` | #164 | `GET /api/v1/chats/{chat_id}:export` returns a `text/markdown` transcript: H1 title, `## You` / `## Utinix` per turn, citations as `[^<message-id>-<ref>]` footnotes with the source title + exact quote; owner-only via Vault RLS; ASCII `Content-Disposition` filename from the masked chat title (I-6). Route declared before the generic `/{chat_id}` so Starlette matches the specific path first. |

PRs #288 and #289 both touch `backend/src/utinix/weave/internal/fsm.py` on adjacent import
lines (`detect_language` vs `fold_char, normalize_for_verify`); whichever lands second
needs a one-line rebase that keeps both imports. The other two shared files
(`api/wiring.py`, `tests/unit/test_api_chat.py`) auto-merge cleanly.

## Stage 5F · 23 Dec merge wave · 11 PRs on main in one day

A big push landed the Weave half of three parallel tracks in one morning, plus the first
real Shield↔Weave bug fix end to end.

| PR | What | Area |
|---|---|---|
| [#293](https://github.com/SujanixPvtLtd/utinix-v1/pull/293) | `AttachmentRepository` port + in-memory fake (ADR 0023 step 1) | vault |
| [#294](https://github.com/SujanixPvtLtd/utinix-v1/pull/294) | Postgres `AttachmentRepository` with RLS and worker functions (step 2) | vault |
| [#295](https://github.com/SujanixPvtLtd/utinix-v1/pull/295) | Lens PDF extractor + MIME signature sniffer (step 3) | lens |
| [#296](https://github.com/SujanixPvtLtd/utinix-v1/pull/296) | Lens DOCX + JSON extractors (step 4) | lens |
| [#297](https://github.com/SujanixPvtLtd/utinix-v1/pull/297) | Shield `scan_upload` gate for chat attachments (step 5) | shield |
| [#416](https://github.com/SujanixPvtLtd/utinix-v1/pull/416) | Four-eyes `ActionRequest` / `ChangeRequest` services (I-8 / I-9, #326) — unblocks Stage 5E Phase 3 | weave |
| [#417](https://github.com/SujanixPvtLtd/utinix-v1/pull/417) | `ShareRepository` port + in-memory fake for chat-share tokens (#163 step 1, I-10) | vault |
| [#425](https://github.com/SujanixPvtLtd/utinix-v1/pull/425) | `shareChat` / `revokeChatShares` / `redeemSharedChat` endpoints (#163 step 4) | weave |
| [#421](https://github.com/SujanixPvtLtd/utinix-v1/pull/421) | Share-link endpoints in `chat.yaml` + ADR [0025](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0025-share-chat-via-hashed-token.md) | contracts |
| [#478](https://github.com/SujanixPvtLtd/utinix-v1/pull/478) | Shield's masked answer + CH-33 cues — closes [#419](https://github.com/SujanixPvtLtd/utinix-v1/issues/419) HANDOVER/REDACT regression | weave |
| [#312](https://github.com/SujanixPvtLtd/utinix-v1/pull/312) | Playbook v2.4 Stage 5E admin plan | docs |

Five follow-ups filed by @lourdu-raju in the same review sweep land as single-fix PRs:

| PR | Issue | What |
|---|---|---|
| [#480](https://github.com/SujanixPvtLtd/utinix-v1/pull/480) | [#458](https://github.com/SujanixPvtLtd/utinix-v1/issues/458) | Lens MIME sniff: incremental UTF-8 decode on the 1 MiB peek (Odia/Devanagari over 1 MiB), drop C1 fallthrough |
| [#481](https://github.com/SujanixPvtLtd/utinix-v1/pull/481) | [#459](https://github.com/SujanixPvtLtd/utinix-v1/issues/459) | Shield `scan_upload`: decode PDF `#xx` name escapes, check DOCX `[Content_Types].xml` for the vbaProject content type |

Queued behind the [#455](https://github.com/SujanixPvtLtd/utinix-v1/issues/455) lead ruling (chat-attached documents are P1 work shipped unflagged in P0):

- [#460](https://github.com/SujanixPvtLtd/utinix-v1/issues/460), [#463](https://github.com/SujanixPvtLtd/utinix-v1/issues/463), [#464](https://github.com/SujanixPvtLtd/utinix-v1/issues/464), [#465](https://github.com/SujanixPvtLtd/utinix-v1/issues/465), [#466](https://github.com/SujanixPvtLtd/utinix-v1/issues/466) — attachment-stack correctness; fixes change shape depending on option A (re-phase) vs B (capability flag off).
- [#461](https://github.com/SujanixPvtLtd/utinix-v1/issues/461), [#467](https://github.com/SujanixPvtLtd/utinix-v1/issues/467) — attachment upload contract + UI refusal handling; both live inside the UI/contract stack #455 is debating.
- [#462](https://github.com/SujanixPvtLtd/utinix-v1/issues/462) — chore list: the live-PR portion shipped in [#297 bb5f1c2](https://github.com/SujanixPvtLtd/utinix-v1/commit/bb5f1c2); rest is on closed PRs and so moot.

Still pending outside this wave:

- **#163 step 3** (Postgres migration + adapter for `ShareRepository`): Indra.
- **#468** `Problem.request_id` drift and **#469** `AuditRow.actor` I-2 regression on #355: Lourdu Raju — block the admin-contracts stack #351–#355.

## Stage 5E · Admin Weave backend (#229, 92 endpoints) · PLANNED (22 Dec)

The admin console catalogues **92 Weave-owned `/admin/v1/*` endpoints** that no backend
serves on `main` today (only `/admin/v1/healthz` and the four `/admin/v1/ingestions`
routes are live). Every agents, assistants and workflows screen in `web/admin/` runs on
MSW mocks. This is the single biggest unbuilt P0 block.

Scope split from `web/admin/src/api/endpoints/*.ts` and confirmed in [#229](https://github.com/SujanixPvtLtd/utinix-v1/issues/229):

| Child | Area | Endpoints | SPA registry |
|---|---|---|---|
| **#230** | agents (overview, registry, runs, approvals, policy, audit, agent-runs, per-agent) | 28 | `web/admin/src/api/endpoints/agents.ts` |
| **#231** | assistants (summary, settings, staff, owners, per-assistant prompts/knowledge/tools/guardrails/tests/rollout) | 33 | `web/admin/src/api/endpoints/assistants.ts` |
| **#233** | workflows (overview, all, templates, runs, tasks, forms, per-workflow builder/runs/settings/versions) | 31 | `web/admin/src/api/endpoints/workflows.ts` |

### Phase 0 · Prerequisites (must land before any child starts)

| Prereq | Issue | Owner | Status (23 Dec) |
|---|---|---|---|
| Admin API contracts foundation — reads only | **#135** | me | **Read-only arc complete, hygiene in flight.** Five stacked PRs awaiting review: [#351](https://github.com/SujanixPvtLtd/utinix-v1/pull/351) conventions + Collections, [#352](https://github.com/SujanixPvtLtd/utinix-v1/pull/352) ACL groups, [#353](https://github.com/SujanixPvtLtd/utinix-v1/pull/353) documents, [#354](https://github.com/SujanixPvtLtd/utinix-v1/pull/354) gateway request log, [#355](https://github.com/SujanixPvtLtd/utinix-v1/pull/355) audit + decision logs. CI on the `backend` job fails on all five — the `Problem.request_id` drift raised in [#468](https://github.com/SujanixPvtLtd/utinix-v1/issues/468), plus the `AuditRow.actor` I-2 regression on #355 raised in [#469](https://github.com/SujanixPvtLtd/utinix-v1/issues/469). Both block merge until the contracts/backend shape is reconciled. |
| Admin API contracts — writes | **#135** (same issue, later steps) | me | **Unblocked by #416 (23 Dec).** Per-resource write endpoints (`actions/*`, PATCH) can each land as one stacked PR now that the four-eyes service is on main. Starts once #351–#355 clear #468 / #469. |
| Vault write primitives (`weave_message_event`, `weave_workflow_step`) | **#306** | Indra | In flight |
| Shared ActionRequest / ChangeRequest services (I-8 / I-9) | **#326** | me | **Done (23 Dec)** — [#416](https://github.com/SujanixPvtLtd/utinix-v1/pull/416) merged `a3d10b8`. Service + port + fake + 12 unit tests. ADR [0024](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0024-four-eyes-action-and-change-requests.md). Wire into #230 / #231 / #233 writes when the write contracts land. |

Phase 0 is the gate. The read half of #135 is now unblocked by this PR's five stacked
contracts — a child can start drafting its reads against the same conventions
(`Limit`, `CursorAfter`, `RequestId`, `CollectionId` parameters; `Unauthorized`,
`Forbidden` responses; the shared `Problem.code` vocabulary; `Tone`/`Stat` schemas;
the `{ items, total, next_cursor? }` envelope). The write half still waits on
issues #326 and #306.

#### What the read contracts give the children

| Convention | Lives in | Used by every child's reads |
|---|---|---|
| Role gate | `Unauthorized` / `Forbidden` responses | `/admin/v1/agents/*`, `/assistants/*`, `/workflows/*` all gate the same way |
| Row-level filtering (I-5) | Documented on each list endpoint; hidden parents return **404 not_found**, not 403 | Agent-run detail reads, assistant drill-downs, workflow version lists all follow this |
| Cursor pagination | `Limit` + `CursorAfter` parameters, `next_cursor` in every list envelope | All ~56 list endpoints across the three children |
| Problem vocabulary | `Problem.code` enum with 9 shared codes | Error paths reuse these, never invent new codes without a contracts PR |
| Display-only strings | Documented pattern (no raw bytes, no PII values, backend formats) | Same for agent-run figures, assistant usage, workflow task counts |

### Phase 1 · One thin vertical slice

Pick **#230 Agents → overview page only**. Smallest coherent user-visible slice and the
most-viewed admin screen. Four PRs stacked, each ≤ 400 lines:

1. `contracts/openapi/admin.yaml` delta + regenerated TS client.
2. `AdminAgentsOverview*` port Protocols in `weave/ports.py` + fakes.
3. FastAPI routes with Keystone role check and I-5 SQL scope.
4. Admin SPA flips `VITE_USE_MOCKS=0` on the `/agents/overview` route only.

Scope — the first six reads:

```http
GET /admin/v1/agents/overview/summary
GET /admin/v1/agents/overview/running-now
GET /admin/v1/agents/registry
GET /admin/v1/agents/runs
GET /admin/v1/agents/approvals
GET /admin/v1/agents/audit
```

Phase 1 is go / no-go for Phase 2. If the contract loop + mocks-off flip works cleanly
for one page, Phase 2 fans out. If it is painful, fix the loop first.

### Phase 2 · Fan out reads (parallel, three owners)

| Child | Reads to ship | Owner (proposed) |
|---|---|---|
| **#230 Agents** remainder | ~8 more reads: `policy/summary`, `policy/settings`, `agents/{id}`, `agents/{id}/settings`, `agents/{id}/recent-runs`, `agent-runs/{id}`, `agent-runs/{id}/overview` | Indra |
| **#231 Assistants** | 16 reads: `summary`, `settings`, list, `staff/summary`, `owners/summary`, `owners/waiting`, per-assistant {prompts, knowledge, tools, guardrails, tests, rollout} | Lourdu Raju, after #309 |
| **#233 Workflows** | 13 reads: `overview/summary`, `needs-attention`, `all`, `runs`, `tasks`, `tasks/summary`, `forms`, `workflow-runs/{id}`, `{id}`, `{id}/builder`, `{id}/runs`, `{id}/settings`, `{id}/versions` | **no viable owner** — biggest gap; lead to assign or delay to a second batch |

Each child = 6–8 PRs ≤ 400 lines. Three parallel owners → ~3 calendar weeks.

### Phase 3 · Writes (I-8 / I-9 four-eyes)

Only after Phase 2 lands and the Phase 0 four-eyes module exists.

| Child | Writes | Invariants |
|---|---|---|
| Agents | `autonomy-policy`, `stop-agents`, `stop-department`, `stop-run`, `pause`, `remind`, `save-policy` | I-8 (actions) + I-9 (policy) |
| Assistants | `new-assistant`, `save-draft`, `change-owner`, `test-promote`, `roll-back`, `approve`, `decline`, `run-tests-now`, `promote-next-stage` | I-8 (owner, approvals) + I-9 (prompt promotion, rollout) |
| Workflows | `new-workflow`×3, `use-template`, `test-run`, `publish`, `change`, `transfer`, `restore`, `remind`, `reassign` | I-8 (transfer, reassign) + I-9 (publish, restore). Plus **I-7 (no OT path)** on `test-run` |

~2 calendar weeks with the same three owners; writes are faster once the Phase 0
module exists — each is one call plus the audit row (I-11).

### Phase 4 · Integration

`#130` (web connect admin to real API end-to-end), flip `VITE_USE_MOCKS=0` on every
agents/assistants/workflows page, axe serious = 0, keyboard passes, Testcontainers
integration per invariant class. Owner: Joel (converse-admin lead). ~1 calendar week.

### Rough calendar

| Phase | Working days |
|---|---|
| Phase 0 | 5 (overlaps with #135 and #306 in flight) |
| Phase 1 | 5 |
| Phase 2 | 15 |
| Phase 3 | 10 |
| Phase 4 | 5 |
| **Total** | **~7 working weeks**, three parallel owners through 2 and 3 |

### Hard asks before anyone starts

1. **Who owns #135?** Without it, no child can start contract-first.
2. **Who owns Workflows (#233)?** None of Indra / Lourdu Raju / me can take a third
   30-endpoint area without dropping something else. Either pull an engineer from
   converse-admin for Workflows, or delay #233 behind #230 and #231.
3. **Four-eyes ADR.** The three children all need `ActionRequest` and `ChangeRequest`
   services. Current code has no shared implementation. Needs an ADR before any write
   endpoint lands (touches I-8, I-9, I-11).
4. **Feature IDs.** All three children carry `TBD from docs/plans/03-utility-implementation-plan.pdf`
   (proposed `AD-AG-*`, `AD-AS-*`, `AD-WF-*`); lead to confirm.

## Scope decision · 21 Dec · PDF / arbitrary-format upload path

Question raised: how should users upload documents (PDF and other formats) for the model
to answer over? Two paths were weighed:

- **(A) Admin-curated collections:** Admin console uploads to a named collection; Lens
  runs detect → extract → mask → chunk → embed → store; Shield scans at ingress; Vault
  RLS filters at retrieval. Approved writes via four-eyes (I-8, I-9); 180-day retention
  for CERT-In (I-11); every answer still cites a verified quote (I-4).
- **(B) Ephemeral chat-attached uploads:** a user drops a file into one chat, Weave
  answers over it, nothing is persisted across sessions.

**Decision (21 Dec): go with (A) for production.** Grounded in I-4 (verified quotes,
reproducible), I-5/I-8/I-9 (approved writes only, enforcement in retrieval SQL), I-6
(mask at ingress, no unmask path) and I-11 (CERT-In retention). (B) is deferred until
after the admin collections flow is live on Spark A.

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
| Chat SPA body contract (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/72 |
| Real-server audit wiring + HMAC key (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/145 |
| Marker-vs-ref refusal (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/181 |
| SSE clean on mid-stream port failure (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/190 |
| G2 chats stored and reopened (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/200 |
| Earlier-turn context to Generator (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/197 |
| ADR 0021 general chat (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/204 |
| ADR 0022 follow-up memory (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/227 |
| ADR 0022 uncited-rewrite fix (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/232 |
| Real chat endpoint behind `VITE_REAL_CHAT` (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/189 |
| Chat citations open the quote (merged) | https://github.com/SujanixPvtLtd/utinix-v1/pull/210 |
| **In-flight #286** usage tokens | https://github.com/SujanixPvtLtd/utinix-v1/pull/286 |
| **In-flight #287** IST as-of | https://github.com/SujanixPvtLtd/utinix-v1/pull/287 |
| **In-flight #288** answer language | https://github.com/SujanixPvtLtd/utinix-v1/pull/288 |
| **In-flight #289** verifier normalisation | https://github.com/SujanixPvtLtd/utinix-v1/pull/289 |
| **In-flight #290** export transcript as markdown | https://github.com/SujanixPvtLtd/utinix-v1/pull/290 |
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
