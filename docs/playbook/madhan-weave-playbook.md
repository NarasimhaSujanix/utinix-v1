# My work, end to end: Madhan

**Utinix v1 · Work playbook · version 1.0 · 15 Dec 2026**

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
| **Where** | `backend/src/utinix/weave/`. In-process in the API; the composition root in `backend/src/utinix/api/` builds the port bundle (`WeavePorts`) once at startup and hands it to the FSM. Runs on Spark A behind Conduit, which fronts Cortex. |
| **Shape** | One async generator, `run_chat_answer(request, ports) -> AsyncIterator[WeaveEvent]`. Ports: `LaneClassifier`, `Retriever`, `Generator`, `QuoteVerifier`, `Clock`. State machine: CLASSIFY → RETRIEVE → SUFFICIENCY (POL-KN-04, 0.45) → GENERATE → PARSE → VERIFY → one REGENERATE on verify fail → FINAL. |
| **Events** | 12-event SSE union, authored in `contracts/sse/events.schema.json`: `message.started/completed/stopped`, `error`, `thinking.delta`, `text.delta`, `block`, `citation`, `tool.started/finished`, `research.step`, `heartbeat`. `citation` is buffered until `verify.ok`, then committed; dropped on fail (I-4). |
| **Code** | WK1 (async FSM + streaming contract): ~1,100 lines Python, standard library + pydantic only. 50 Weave unit tests, < 0.3 s. `sse-starlette` and `structlog` land in the follow-up `api.chat` PR that actually imports them. On the branch today, not yet on main. |
| **Status** | WK1 ready for review: draft [PR #37](https://github.com/SujanixPvtLtd/utinix-v1/pull/37) on branch `feat/CH-32-weave-orchestrator`. Needs `api.chat` and a live test before merge. |

## Who waits on me, and who I wait on

| Person | Layer | Between us | Status |
|---|---|---|---|
| Ajith | Converse chat | Weave offers `/api/v1/chat/*` + the 12-event SSE stream; Ajith renders citations and handles `Last-Event-ID` reconnect | Contract first; `api.chat` is my next task |
| Dasharatha | Conduit | Weave calls `GatewayPort.stream` / `complete`; I turn `GatewayFailure` into an SSE `error` event | On main: `GatewayPort`, `FakeGateway`, `GatewayFailure`. His Stage 7 needs my OK on error mapping; I owe him a yes/no this week |
| Indra | Vault | `RetrievalPort.retrieve(principal, text, as_of)` returns evidence chunks the user is allowed to see (I-5) | On main as the port; permissioned retrieval SQL is in progress |
| Narashimha | Lens | rerank + pack; scores feed POL-KN-04 (0.45 sufficiency gate) | Ready behind the Lens port |
| Lourdu Raju | Cortex | `ChatModelPort.stream/complete`, structured output with xgrammar, tokeniser-aware limits | Ready; I consume it through Conduit |
| Kartick | Shield + Proof | `shield.check_input/output`, `shield.mask`; Proof is my eval harness partner | Masking at ingress ready; eval runtime is WK5 |
| Rajesh | Keystone | `keystone.current_user()` gives me `Principal`; identity never comes from the request body (I-2) | Ready; `api/` wires it |
| Joel | Converse admin | Admin endpoints for collections, documents, gate, request log | After WK4 (persistence + CERT-In retention) |

## Stage 0 · Spec and design · DONE (15 Dec)

- **Who:** me, with feedback from the project lead and the Weave README on main.
- **What I did:** read the three product PDFs (`docs/plans/01-production-plan.pdf`,
  `02-layer-tool-options.pdf`, `03-utility-implementation-plan.pdf`), the Weave README's P0 scope,
  and the SSE schema. Picked the top-1% scope with the user: one async FSM, Pydantic strict,
  structured output, buffer-then-commit citations, deterministic verifier, Clock port for replay,
  phased delivery.
- **Written up:** [the design doc](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/superpowers/specs/2026-12-15-weave-top-1-percent-design.md)
  (~700 lines: intent, 10 ports, 12-event contract, structured-output schema with xgrammar
  carve-outs, 4 Vault tables for replay and outbox, agent loop state machine, observability,
  eval harness split) and [the WK1 plan](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/superpowers/plans/2026-12-15-weave-wk1-async-fsm.md)
  (9 tasks: dependencies, EvidenceChunk metadata, Clock, verifier normalisation, event union,
  async ports, FSM, public surface, CI).
- **Done when:** approach picked, scope clear, invariants named. **Proof:** both files on the
  feature branch.

## Stage 1 · WK1, async FSM and streaming contract · DONE (15 Dec, on branch)

- **Who:** me, inline, task by task; one fresh-context review at the end.
- **What I built,** in the same order as the commits on
  [`feat/CH-32-weave-orchestrator`](https://github.com/SujanixPvtLtd/utinix-v1/tree/feat/CH-32-weave-orchestrator):

| # | Commit | What it adds |
|---|---|---|
| 1 | `c204a31` | [ADR 0018](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0018-weave-event-contract.md) (event contract). `sse-starlette` + `structlog` were in this commit at first; dropped on PR review because nothing in this PR imports them — they'll land with the `api.chat` wrapper. |
| 2 | `a544fce` | `EvidenceChunk` carries the SSE `citation` payload: `document_version_id`, `clause_id`, `title`, `page`. |
| 3 | `66f42b7` | `Clock` port with `SystemClock` + `FakeClock`; the FSM never reads wall time directly. |
| 4 | `8980228` | `normalize_for_verify`: NFC + curly-quote fold + whitespace collapse + en/em-dash/minus fold, so the model's quote and the stored chunk always compare the same way. |
| 5 | `b5a2c67` | 12 `WeaveEvent` variants (Pydantic `extra="forbid"`, strict, frozen), `EventEmitter` with monotonic `seq`, `CitationBuffer.add/drop/commit`. |
| 6 | `d107349` | Async `LaneClassifier`, `Retriever`, `Generator`, `QuoteVerifier` ports and fakes; `Retriever` takes `(user_hash, groups, collections)` so Vault owns I-5. |
| 7 | `5bbe74c` | `internal/fsm.run_chat_answer`: the async state machine with buffer-then-commit and one regenerate; sync `orchestrator.py` deleted. |
| 8 | `86f3d10` | `api.run_chat_answer` public wrapper + `ChatAnswerRequest` + `WeavePorts`; full exports from `utinix.weave`. |
| 9 | `24aa2ca` | WK1 CI pass: ruff ✓, pyright strict 0/0/0 ✓, import-linter 3/3 ✓, forbidden-import grep clean. |

- **Gates on the branch:** 48 Weave tests pass, full backend suite 419/419 (2 pre-existing pulse
  failures on Windows chmod semantics, unrelated to Weave).
- **Done when:** the FSM streams the 12-event contract, cancellation is clean, verify-then-commit
  holds. **Proof:** [PR #37, draft](https://github.com/SujanixPvtLtd/utinix-v1/pull/37).

## Stage 2 · Merge main, audit, fix, review · NEXT (half a day)

- **Who:** me, with a fresh-context reviewer (Opus-max or Lourdu Raju) on the whole branch.
- **What I do:**
  - Already done: pulled `origin/main` into the branch, merged `2cb76b1` (Conduit P0, Forge,
    pulse); the only conflicts were in `backend/pyproject.toml` and `backend/uv.lock` and were
    resolved in merge `f7b3212`.
  - Still to do: push the merge, invite the reviewer, grade their findings by effect (not by
    label), fix Critical and Important with a failing test first, defer Minor with a line in
    the ledger.
  - Six likely bites I keep on a short list for the reviewer (the plan's Review Focus):
    1. **Cancellation mid-stream** must leave the connection empty, not half-formed.
    2. **Regenerate-fail** must never emit a `citation`.
    3. **Score=None** chunks must skip sufficiency, not fall through it.
    4. **Unicode traps** in quotes (NFC, NBSP, curly, en/em-dash).
    5. **`seq` monotonicity** across overlapping awaits.
    6. **Out-of-scope lane** must short-circuit retrieval (never call Vault).
- **Done when:** PR reviewed, Critical and Important fixed with RED→GREEN tests, Minor deferred
  in the ledger. **Proof:** PR #37 marked ready, ledger closed.

## Stage 3 · `api.chat`: the composition root and the SSE surface · NEXT (2–3 days)

- **Who:** me, with Ajith (consumer) and Dasharatha (gateway errors).
- **What I do:** this is the piece that turns the FSM into a wire response. Weave the module ends
  at `run_chat_answer`; `api.chat` is where it meets Starlette.

  - `POST /api/v1/chat/messages`: validates the request, builds a `ChatAnswerRequest` from the
    verified session (I-2; never from the body), resolves `collections` from the thread, and
    streams `run_chat_answer` through `sse_starlette.EventSourceResponse` with
    `X-Accel-Buffering: no` and a 15-second ping.
  - `GET /api/v1/chat/messages/{id}/stream`: resume from `Last-Event-ID` using the
    `weave_message_event` table (5-minute TTL, byte-identical replay). That table lands in WK4;
    until it does, reconnect returns `409 message_closed`.
  - **Error mapping:**  each `GatewayFailure` becomes one SSE `error` event (`code`,
    `retry_after_s`), then `message.completed{outcome: refused, refusal_type}` if the error ends
    the run.
  - **Admin stubs:** the P0 endpoints in `contracts/openapi/chat.yaml` get real handlers against
    the fakes; the console wires up in a later stage.
- **Done when:** the dev API answers a real question end to end, cancellation on the client's
  close propagates to the FSM, the SSE schema round-trips every event this release emits.
  **Proof:** a run through the office network from a curl, and a test that drives the FastAPI
  TestClient through all 12 event types.

## Stage 4 · Live smoke test on Spark A · NEXT (half a day)

- **Who:** me, with Lourdu Raju's OK. Spark A is the serving box.
- **What I do:** small, bounded smoke first, not load.

    ```bash
    ssh -N -L 18000:127.0.0.1:18000 -L 14318:127.0.0.1:14318 <me>@192.168.0.127
    ```

    Set `UTINIX_CORTEX_URL_REASON=http://127.0.0.1:18000`,
    `UTINIX_OTLP_ENDPOINT=http://127.0.0.1:14318`, then:
  - One `reason` policy question with a verified citation → `answered`.
  - One off-corpus question → `refused{not_found}` with no `citation` on the wire.
  - One cancelled stream → `message.stopped{user}`, generator stops within 1 s.
  - One request with a chunk whose quote has NBSP + curly quotes → still answers (normaliser
    passes).
  - Confirm the `weave.*` span in Grafana → Explore → Tempo has `gen_ai.usage.input_tokens` and
    `gen_ai.usage.output_tokens` but **no content** (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=no_content`).
- **Done when:** the four smokes pass and the trace carries no user text (I-1). **Proof:**
  screenshots of the Tempo spans in the PR.

## Stage 5 · Admin, request log, feedback and chat-list · NEXT (2 days)

- **Who:** me with Indra (storage) and Joel (console).
- **What I do:** contracts first, then handlers.
  - `POST /api/v1/chat/messages/{id}/feedback`: stores thumbs + reason, never any text; private
    class `PER`, 180-day retention.
  - `GET /api/v1/chat/threads` and `GET /api/v1/chat/threads/{id}`: paged; owner-only.
  - **Vault:** add `weave_message_event` (5-min TTL) for reconnect and `weave_workflow_step` (append
    only, UNIQUE(workflow_id, step_key), 180-day retention for CERT-In).
- **Done when:** the console shows real feedback rows and real thread lists, no text in the logs.
  **Proof:** contract tests green; a leak probe against the thread endpoint stays at zero.

## Stage 6 · Eval harness and the first golden set · NEXT (3 days)

- **Who:** me with Kartick (Proof runtime), using Lourdu Raju's deterministic Cortex replays.
- **What I do:** split evals so a model-opinion call never blocks a merge.
  - **In Weave (deterministic):** citation-validity (100% required on P0), refusal-type accuracy
    (≥ 90%), false-refusal rate (track, target < 10%).
  - **In `proof_runtime` (judged):** faithfulness and answer-relevancy; disagreement with human
    labels uses Cohen's κ ≥ 0.6 before a judge's score counts.
  - **Golden set:** JSONL, at least 20% in a refusal stratum (`not_found`, `not_permitted`,
    `out_of_scope`). EX-01 (C-17/2025) and EX-07 ride the cassette so verify behaviour is
    reproducible.
- **Done when:** `make eval-weave` runs locally in under a minute and CI fails when citation
  validity dips below 100%. **Proof:** nightly eval posts to Pulse; one Weave change that broke
  verify was caught in review by a cassette diff.

## Stage 7 · Agent loop (CH-* L2) · LATER

- **Who:** me, with Kartick (guard side-channel) and Lourdu Raju (model budget).
- **What I do:** keep the same FSM shape; add the agent states (CLASSIFY → PLAN → ACT → OBSERVE
  → FINAL) and the GUARD side-channel.
  - **RunBudget:** steps, deadline, INR cost, records touched; a step that would exceed any one
    ends the run with `message.completed{refused, kill_switch}`.
  - **KillSwitch:** POL-AG-07, 10-minute auto-revert; only a four-eyes approval keeps a run live
    past the limit.
  - **Tool registry:** hash-pinned, with the POL-AG-04 never-list enforced at registration time.
  - The agent's `run_id` is the SSE `message_id`, so one connection = one agent run and reconnect
    rules are unchanged.
- **Done when:** a two-tool research run (lookup, then paraphrase) answers with a verified
  citation and a `research.step` trace. **Proof:** replay of a cassette run yields byte-identical
  events.

## Stage 8 · Durable workflow and approvals · LATER

- **Who:** me with Indra.
- **What I do:**
  - `WorkflowStore` backed by `weave_workflow_step`; `claim` uses `FOR UPDATE SKIP LOCKED`.
  - Scheduler on a Postgres advisory lock.
  - Approval checkpoint: the workflow row moves to `awaiting_approval`, the connection closes,
    and resume runs through `load_history` when approval lands. No 72-hour `await`.
  - `OutboxPublisher` for every external side effect so a crashed run doesn't send a message
    twice (I-8).
- **Done when:** a research run paused for approval, resumed on another process, finishes with
  the same `message_id` and the same `seq` sequence.

## Stage 9 · Replace sync baselines and legacy helpers · LATER

- **Who:** me, after WK2–WK4 land.
- **What I do:** remove `api.decide_answer` (kept as a shim for the eval harness and the
  verification tests); make the eval harness consume the FSM directly.

## Commands

Run from `backend/`. On Windows, run the steps one by one, because `make` needs bash.

```bash
uv sync --locked                                    # venv from the lockfile
uv run ruff check . && uv run ruff format --check . # lint + format
uv run pyright                                      # strict types (0 errors)
uv run lint-imports                                 # module walls (3 kept)
uv run pytest tests/unit -q                         # full backend unit suite
uv run pytest tests/unit/test_weave*.py tests/unit/test_weave_fsm.py -q   # Weave only (48 tests)
uv run pytest tests/unit/test_weave_fsm.py -v        # the 6 Review-Focus tests
make ci                                             # all of the above (Linux / Spark)
```

Render this playbook to PDF (needs `markdown` and Chrome):
`python3 docs/playbook/render.py docs/playbook/madhan-weave-playbook.md`

## Links (all public)

| What | Link |
|---|---|
| Repository | https://github.com/SujanixPvtLtd/utinix-v1 |
| WK1 PR (draft) | https://github.com/SujanixPvtLtd/utinix-v1/pull/37 |
| This playbook (Markdown) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/madhan-weave-playbook.md |
| Weave README (layer guide) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/backend/src/utinix/weave/README.md |
| Top-1% design doc | https://github.com/SujanixPvtLtd/utinix-v1/blob/feat/CH-32-weave-orchestrator/docs/superpowers/specs/2026-12-15-weave-top-1-percent-design.md |
| WK1 plan | https://github.com/SujanixPvtLtd/utinix-v1/blob/feat/CH-32-weave-orchestrator/docs/superpowers/plans/2026-12-15-weave-wk1-async-fsm.md |
| ADR 0018 (Weave event contract) | https://github.com/SujanixPvtLtd/utinix-v1/blob/feat/CH-32-weave-orchestrator/docs/adr/0018-weave-event-contract.md |
| SSE event contract | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/contracts/sse/events.schema.json |
| Conduit guide (gateway I call) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/backend/src/utinix/conduit/README.md |
| Dasharatha's playbook (Conduit) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/dasharatha-conduit-playbook.md |
| Lourdu Raju's playbook (Cortex / Forge / Pulse) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/lourdu-raju-e2e-playbook.md |
| Grafana (office LAN) | http://192.168.0.127:13000 |

## Research sources (15 Dec 2026)

- OpenTelemetry GenAI semantic conventions and `NO_CONTENT`:
  [opentelemetry.io](https://opentelemetry.io/docs/specs/semconv/gen-ai/) ·
  [Instrumentation env var](https://github.com/open-telemetry/opentelemetry-python-contrib/blob/main/instrumentation/opentelemetry-instrumentation-vertexai/README.rst)
- Server-sent events, nginx buffering, `Last-Event-ID`:
  [MDN SSE](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events) ·
  [Starlette + sse-starlette](https://github.com/sysid/sse-starlette)
- xgrammar for JSON-Schema-constrained decoding:
  [xgrammar GitHub](https://github.com/mlc-ai/xgrammar) ·
  [vLLM structured outputs](https://docs.vllm.ai/en/latest/features/structured_outputs.html)
- Buffer-then-commit citations against "render then retract":
  [Anthropic Claude citations](https://docs.anthropic.com/en/docs/build-with-claude/citations)
- Async generator cancellation and `athrow`:
  [PEP 525](https://peps.python.org/pep-0525/) ·
  [asyncio docs on cancellation](https://docs.python.org/3/library/asyncio-task.html#asyncio.CancelledError)

## Uncertain points, marked so nobody treats them as settled

- **`thinking.delta` in P0:** the event is in the SSE schema today; I'm not sure we want it
  streamed to the browser yet. Open question for the design doc §9.
- **Approver pool for ActionRequest** (Stage 8): one pool or per-department? Open for Kartick +
  the leads.
- **HMAC `SECRET` rotation** for user-id correlation across spans (telemetry only): I don't have
  an owner for rotation yet.
- **`weave_workflow_step` retention:** 180 days for CERT-In; I-11 says "logs in India", and we
  need to confirm the storage class in Vault (plain table vs. partitioned by month).
- **Score threshold 0.45** (POL-KN-04): this is the plan's default, not measured on the real
  rerank. Stage 6 tunes it on the golden set, through a four-eyes ChangeRequest (I-9).
- **Cancellation under FastAPI's anyio:** proven in unit tests via `agen.athrow(CancelledError)`,
  not yet under live client disconnect (Stage 4).
