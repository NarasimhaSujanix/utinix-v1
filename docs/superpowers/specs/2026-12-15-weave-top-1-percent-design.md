# Weave — top-1% production design

- Status: Draft (awaiting owner approval)
- Date: 2026-12-15
- Owner: Madhan (Weave layer)
- Audience: a talented Python builder joining the Weave layer cold; adjacent-layer owners (Lens, Cortex, Vault, Proof, api.chat) for port contracts
- Supersedes: nothing (first Weave design doc)
- Companion ADRs to write during build: ADR-0003 (Weave event contract), ADR-0004 (WorkflowStore schema), ADR-0005 (quote-then-answer JSON schema), ADR-0006 (POL-AG-04 never-list as code).

## 1. Intent and why

Weave is the answer engine. Everything the user ever asks goes through it: chat answers over policy, draft generation, agent runs, scheduled tasks. The previous attempt at this product landed at **73% correct answers with 20% false refusals** — the plan calls out five specific failure modes with mechanical countermeasures. Weave is where those countermeasures live.

The current code ships CH-32's phase-6 vertical (lane classification, retriever/generator ports, deterministic verifier, 0.45 sufficiency gate, typed refusal, one regenerate) as a synchronous orchestrator. That was a correct minimum for the feature. It is not a shape that supports:

- streaming (CH-19); the UI needs tokens as they arrive;
- reconnect / background completion (CH-21); a disconnected user needs to come back and find the stream still running;
- multi-step agent runs (AG-01..25); the plan reserves this for phase 3+ but the state machine is shared with the chat answer flow, so a split design forces a later rewrite;
- scheduled runs (SC-*); cron-like fires that spawn agent runs;
- rigorous observability with NO_CONTENT (I-1);
- a hermetic evaluation harness that keeps the five-number phase gate honest.

This document specifies the shape that supports all of it, in six weeks, as **phased PRs each under 400 changed lines** (AGENTS.md rule).

Why act now: the branch `feat/CH-32-weave-orchestrator` is open with the sync-only vertical. Shipping it as-is would set a sync shape that other layers (api.chat, Cortex) would compile against — and we'd pay interest when we re-port it to streaming. The right moment to switch to the async state-machine shape is before `api.chat` is written.

## 2. Goals, non-goals, anti-goals

### Goals

1. One **unified async state machine** that runs both the chat-answer path (1-step) and agent-loop path (multi-step), so they share caps, kill switch, event stream, observability and eval.
2. **Streaming-native public API**: `AsyncIterator[WeaveEvent]` as the primary contract. The 12-event SSE union in `contracts/sse/events.schema.json` is the wire shape; Weave produces those events with monotonic `seq` for Last-Event-ID resumption.
3. **Deterministic in-Weave testing**: unit tests use fakes, never a network, DB or judge model. JSONL cassettes keep eval reproducible in CI under the 400-line PR rule.
4. **Rigorous invariants enforced in code** (I-1 NO_CONTENT, I-4 grounded citations, I-7 OT never-list, I-8 four-eyes approvals, I-10 128-bit share-link tokens, I-11 audit discipline) with an automated test per invariant.
5. **Durability by port, not framework**: a `WorkflowStore` port Weave defines and Vault implements; no DBOS/Temporal/Celery dependency; one TX = step write + history row; outbox for external side-effects.
6. **Clean adjacent-layer contracts**: `Retriever`, `Generator`, `LaneClassifier`, `QuoteVerifier`, `WorkflowStore`, `OutboxPublisher`, `Scheduler`, `ToolDispatcher`, `ApprovalGate`, `WeaveEvaluator`, `JudgeClient`. Each has a fake next to it.

### Non-goals (we rely on another layer)

- Model calls (Cortex owns `httpx` to model servers and `gen_ai.*` instrumentation).
- SQL writes (Vault owns `sqlalchemy`/`psycopg` and migrations).
- Retrieval scoring and rerank (Lens).
- Permission filtering at the data layer (Vault SQL; I-5 fail-closed).
- PII masking at ingress (Shield; I-6).
- Guard groundedness + criteria (Shield; log-only P0–P1).
- Audit row persistence (Audit; Weave emits events, Audit writes the HMAC'd rows).
- Judge model invocation for non-deterministic eval metrics (Proof / `proof_runtime`).
- OTel exporter config, structlog JSON renderer (Pulse owns global config; Weave only emits).

### Anti-goals (what would make this a failure even if it works)

- **Any content on a span, metric label, or log event.** User text, email, tokens, aadhaar, phone, consumer number — never. Each sprint ships a regression test for this.
- **The agent loop and chat answer drift into two code paths.** This is the primary structural risk of the previous sync design and the reason we are rewriting.
- **`except Exception: pass` or silent fallbacks.** ruff S110/BLE001 already block this; the design must not create pressure to write it.
- **Semantic cache without permission keying.** The plan forbids this unless key includes user permission set hash + corpus version hash (plan §4.4). We will not ship a semantic cache in this phase; if ever added, it comes back through this gate.
- **Tool approval = token theater.** An ActionRequest approval that can be forged, replayed or self-approved. The approver must never equal the requester, and the ActionRequest hash must cover (diff, risk, preview) committed at request time.
- **Refusals that reveal protected content.** `not_permitted` text must not disclose what the hidden content is. Default text matches `not_found` + "ask your administrator".
- **A kill switch that leaks long reads.** POL-AG-07's 10-minute auto-revert implies the switch must cancel in-flight provider reads, not just flag future ones.

## 3. Constraints (hard, from repo and plan)

Enforced by CI and hooks; this doc only names them:

- **Python 3.13, uv, FastAPI, Pydantic v2, SQLAlchemy 2 async + psycopg 3, Alembic, pytest, ruff, pyright strict, import-linter** (backend/AGENTS.md).
- **Module walls**: Weave is in the application layer, imports only from domain/foundation; cannot import sibling application layers; cannot import Lens/Cortex/Vault/Shield/Keystone directly — only via ports; only Cortex/Relay import `httpx`; only Vault imports SQL.
- **Layer shape** (backend/AGENTS.md): `api.py`, `ports.py`, `fakes.py`, `internal/` — every port has a production-fidelity fake.
- **Dependency add rule**: every new dependency's licence stated in the PR; CI licence scan incoming (ADR-0002). This design adds only pydantic (already in), structlog (BSD-3-Clause), opentelemetry-api (Apache-2.0), opentelemetry-sdk (Apache-2.0), opentelemetry-semantic-conventions (Apache-2.0), sse-starlette (BSD-3-Clause), croniter (MIT). All OSI-permissive.
- **PR size**: ≤ 400 changed lines excluding generated files and fixtures (AGENTS.md). Phased delivery below respects it; `size/large-ok` label needed only on the WK3 state-machine PR by design.
- **Contracts first** (contracts/README.md): `contracts/sse/events.schema.json` and `contracts/blocks/*` are the source of truth. Generated clients regenerate on change.
- **Invariants** (backend/AGENTS.md): I-1 (NO_CONTENT), I-4 (verified citation or typed refusal), I-5 (permission in SQL), I-7 (no OT tools), I-8 (four-eyes approvals), I-10 (share-link entropy and hashing), I-11 (CERT-In 6h incident, 180-day logs in India).
- **CERT-In**: audit rows live 180 days in India, NTP to NIC/NPL. Weave emits audit *events*; Audit layer persists them.
- **Memory rule**: Spark A keeps 30 GiB free; Weave itself has a small memory footprint, but any in-memory cache we add gets a configured ceiling.
- **No commented-out code, no `# type: ignore` without reason** (ruff ERA, pyright strict).

## 4. Approaches (the three ways considered)

### A — State-machine-first unified (picked)

Build the shared async state machine, ports, event contracts, OTel wiring, in-memory fakes FIRST. Chat answer is immediately a 1-step case; agent loop is multi-step on the same machine. Durability is a port swap from in-memory to Vault-backed. Insight from the research: chat answer and agent run share a state machine (`CLASSIFY → PLAN → ACT → OBSERVE → …`) where chat answer is the degenerate 1-step case whose only tool is `final_answer`. Building them separately duplicates the state machine, caps, kill switch, cancellation, event bus and eval surface. Picked because (a) matches the user's "full Weave scope" choice, (b) no mid-project rewrites, (c) still ships CH-32 end-to-end at WK1 under the ≤400-line PR rule.

### B — Plan-phase-gate aligned (not picked)

Chat answer vertical first at top-1% quality (streaming + OTel + eval), then agent loop, then durability. Each milestone maps 1:1 to a plan phase gate. Rejected because the chat orchestrator gets rewritten in WK3 when we add the agent loop (they share the state machine). Research explicitly called this out — "Simon Willison's agent definition" and Pydantic AI graph both treat chat answer as a 1-step agent run. Duplicating the code for a 2-week head start loses more time than it saves.

### C — Agent-loop-first (not picked)

Build the agent loop first with in-memory durability, then chat answer is a 1-step agent run, then Vault-backed storage. Technically the cleanest architecture but departs from the plan's phase ordering. Rejected because stakeholders read the plan left-to-right; "weave ships nothing user-visible for two weeks" is a political cost we don't need to pay when A delivers an identical architecture plus visible chat progress every week.

## 5. The design

### 5.1 Public surface (`backend/src/utinix/weave/api.py`, final shape)

Two entry points:

```python
async def run_chat_answer(
    *,
    request: ChatAnswerRequest,
    ports: WeavePorts,
) -> AsyncIterator[WeaveEvent]: ...

async def run_agent(
    *,
    request: AgentRunRequest,
    ports: WeavePorts,
) -> AsyncIterator[WeaveEvent]: ...
```

Both delegate to the same internal `OrchestratorFSM(mode=chat|agent)`. The difference is only the planner node's constraint set: in chat mode the only allowed `next` is `{final, refusal}`; in agent mode it's `{final, refusal, tool}`.

`ChatAnswerRequest` carries:
- `message_id: UUID` (idempotency key, from the api.chat `Idempotency-Key` header)
- `chat_id: UUID`
- `thread_id: UUID`
- `query: str`
- `lane_override: Lane | None`
- `as_of_override: str | None`
- `sufficiency_threshold: float = 0.45`
- `deadline_s: float = 30.0`
- `stream_thinking: bool = False`
- `assistant_id: str | None` (CH-30 context rules; resolved to prompt+tools+collections by api.chat before calling)

`AgentRunRequest` extends it with:
- `run_id: UUID`
- `budget: RunBudget` (caps)
- `assistant_id: str` (required)
- `approver_user_hash: bytes | None` (set by api.chat after keystone resolves approver — approver != requester is enforced here, I-8)

`WeavePorts` is a frozen dataclass bundling every port instance the FSM needs; one for test wiring (in-memory fakes), one for prod wiring (Vault / Cortex / Lens / Audit / Conduit adapters).

### 5.2 State machine

Six states, one transition table, GUARD side-channel:

```
START → CLASSIFY → SUFFICIENCY → PLAN → ACT → OBSERVE → (PLAN | FINAL | REFUSE)
                                                                            → END

GUARD is run before and after every state transition and every port call.
GUARD terminates with `cap_exceeded | kill_switch | cancelled | error.{class}`.
```

| State | What it does | Ports used | Emits |
|---|---|---|---|
| CLASSIFY | Resolve lane + as-of from query (bypassed if `lane_override`) | `LaneClassifier` | `message.started` |
| RETRIEVE | Pull ACL-filtered chunks for the resolved lane and as-of | `Retriever` | `research.step{kind: retrieve}` |
| SUFFICIENCY | Top rerank score ≥ threshold or refuse (POL-KN-04) | none | `research.step{kind: sufficiency}` on refuse |
| PLAN | Ask model for next step; strict JSON; quote-then-answer schema | `Generator`, `Cortex` via port | `thinking.delta` (shadowed) |
| ACT | Chat: produce tokens and draft citations; agent: dispatch allowed tool | `Generator.stream` or `ToolDispatcher.dispatch` | `text.delta`, `tool.started`, `tool.finished` |
| OBSERVE | Append tool result to context; run `VERIFY` on any text produced | `QuoteVerifier` | `citation` (post-verify only) |
| REGENERATE | On verify failure, one retry with error summary in prompt (the one-regenerate rule) | `Generator` | internal only |
| FINAL | Emit verified `citation` events, then `message.completed{outcome: answered}` | `Audit` | `citation`, `message.completed` |
| REFUSE | Emit `message.completed{outcome: refused, refusal_type}` | `Audit` | `message.completed` |
| CANCEL | Respond to kill switch / client disconnect / cap-exceeded | `Audit` | `message.stopped{reason}` |

GUARD checks, in order, on every entry to a state and every port call:
1. `kill_switch.check()` — raises `KillSwitchEngaged` if engaged.
2. `budget.check(meter, now)` — raises `CapExceeded(dimension)` on step/time/cost/records.
3. `asyncio.CancelledError` propagation — client disconnect flows up.

Every `await` inside a state is wrapped with `asyncio.timeout_at(budget.deadline)` so long native reads (provider HTTP, DB) die at the cap, not after it. Research finding: a cooperative-flag-only cancellation leaks long reads (Hermes bug); a task-cancel-only leaves executors running (Onyx PR #16021).

### 5.3 Event contract

Weave emits exactly the 12 events in `contracts/sse/events.schema.json`. Mapping of FSM output to events:

| FSM output | Event | When |
|---|---|---|
| CLASSIFY start | `message.started{model_alias, assistant_id}` | 1 per run |
| PLAN produces thinking | `thinking.delta{delta}` | 0+ per plan; off by default, see §5.11 |
| ACT token | `text.delta{delta}` | 1+ per generation |
| VERIFY ok | `citation{ref, chunk_id, doc_id, page, quote}` | 1+ per answered run; **held back** until verifier returns ok |
| ACT dispatches tool | `tool.started{tool_name, tool_call_id}` | 1 per tool call |
| ACT receives tool result | `tool.finished{tool_call_id, outcome}` | 1 per tool call |
| OBSERVE agent step boundary | `research.step{step_index, kind, note}` | 1 per step boundary |
| periodic | `heartbeat` | every 15s |
| FINAL | `message.completed{outcome: answered, usage, refusal_type: null}` | 1 per answered run |
| REFUSE | `message.completed{outcome: refused, refusal_type}` | 1 per refused run |
| CANCEL | `message.stopped{reason: user | timeout | kill_switch}` | 1 per cancelled run |
| error terminal | `error{code, retry_after_s}` | 1 per errored run |
| block | `block{...}` | reserved — not emitted in phase 6 |

**Buffer-then-commit** rule: `citation` events are held in a per-run buffer until `QuoteVerifier.verify` returns ok for the full text. If verify fails, buffered citations are discarded and REGENERATE enters; on second failure, REFUSE emits with `refusal_type: not_found` and no `citation` events ever shipped. This prevents the "render then retract" bug every other RAG chat system suffers.

`seq` is a per-connection monotonic counter stored server-side keyed by `(thread_id, message_id, seq)` in a Vault table. On reconnect with `Last-Event-ID`, Weave replays from `seq > last` out of the step history — see §5.7 CH-21.

### 5.4 Structured output contract

Cortex's constrained JSON output follows this discriminated-union schema (full spec in `contracts/blocks/weave.answer.schema.json`, to be created in PR WK2):

```python
class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    chunk_id: Annotated[str, StringConstraints(max_length=128)]
    text: Annotated[str, StringConstraints(min_length=1, max_length=1200)]
    char_offset: int | None = Field(default=None, ge=0)

class Answered(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    kind: Literal["answered"]
    quotes: Annotated[list[Quote], Field(min_length=1, max_length=8)]
    answer: Annotated[str, StringConstraints(min_length=1, max_length=4000)]
    refs: Annotated[list[int], Field(min_length=1)]

class Refused(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    kind: Literal["refused"]
    refusal_type: Literal["not_found", "not_permitted", "out_of_scope"]
    reason: Annotated[str, StringConstraints(max_length=240)]

Verdict = Annotated[Answered | Refused, Field(discriminator="kind")]

class ModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    verdict: Verdict
```

For agent mode we extend with a third branch:
```python
class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    kind: Literal["tool"]
    tool: Annotated[str, StringConstraints(max_length=128)]
    args: dict[str, Any]
    tool_schema_sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
```

Schema constraints picked to survive xgrammar's known omissions (research finding): always set `type`; no `patternProperties`/`allOf`-with-branches/`uniqueItems`; no regex with lookahead; semantics (quote count, refs ⊆ cited `chunk_id`s, no duplicate refs) validated in a `model_validator` **after** parse. `strict=True` blocks int→str coercion; `extra="forbid"` catches drift; `frozen=True` makes outputs hashable for audit.

**Retry rule**: a single `ValidationError` from strict parse → ONE regenerate with the error summary added to the prompt → typed refusal (`not_found` with `reason: generation_schema_invalid`). No `json_repair`; it hides prompt bugs.

### 5.5 Deterministic quote verification

`verify_citations` normalizes both sides before exact substring check:

1. **Unicode normalize** to NFC (handles composed/decomposed accents, BOM).
2. **Quote fold** — curly single + double quotes → ASCII.
3. **Whitespace collapse** — `\s+` → single space; strip leading/trailing.
4. **Dash fold** — en-dash, em-dash, minus → `-`.
5. **Case preserved** — policy quotes depend on casing ("Right to Information Act").

The normalized form is stored on the audit row so verification is reproducible. Rejecting semantic paraphrase stays strict (I-4) but the four normalizations close the 20%-false-refusal gap the previous attempt bled on. Test fixture per Unicode trap: BOM, NBSP, curly apostrophe, en-dash.

Interface stays `verify_citations(citations, evidence) -> VerificationResult` as today; implementation gets the normalization pass.

### 5.6 Ports (`backend/src/utinix/weave/ports.py`, final shape)

Each is a `@runtime_checkable Protocol`. Every port has a fake next to it in `fakes.py` with production semantics.

**Classifier**
```python
class LaneClassifier(Protocol):
    async def classify(self, query: str) -> LaneDecision: ...
```

**Retrieval**
```python
class Retriever(Protocol):
    async def retrieve(
        self, *, query: str, lane: Lane, as_of: str | None,
        user_hash: bytes, groups: frozenset[str], limit: int = 20
    ) -> Sequence[EvidenceChunk]: ...
```

Note the signature change from current sync: `retrieve` now takes `user_hash + groups + lane + limit`. Permission filtering (I-5) happens in Vault SQL; Weave passes the identifiers, never decides. Lens does rerank inside Vault's retrieve call. `EvidenceChunk.score` is required in production (set `score=None` only in unit test fakes).

**Generation** (streaming)
```python
class Generator(Protocol):
    def stream(
        self, *, query: str, evidence: Sequence[EvidenceChunk], lane: Lane,
        as_of: str | None, mode: Literal["chat", "agent"],
        regenerate_hint: str | None = None,
    ) -> AsyncIterator[GenToken]: ...
    # yields GenToken(kind: "text"|"tool_call_arg"|"json_slice", delta: str, done: bool)

    async def parse(self, buffer: str) -> ModelOutput: ...
    # strict parse of accumulated buffer after stream closes; raises ValidationError
```

**Quote verifier**
```python
class QuoteVerifier(Protocol):
    async def verify(
        self, citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
    ) -> VerificationResult: ...
```

**Durability**
```python
class WorkflowStore(Protocol):
    async def enqueue(self, *, workflow_id: UUID, kind: str, input_digest: bytes,
                      user_id_hmac: bytes, scheduled_at: datetime | None = None,
                      priority: int = 0, max_attempts: int = 1) -> None: ...
    async def claim_next(self, *, worker_id: str, kinds: Sequence[str],
                         lease: timedelta) -> WorkflowClaim | None: ...
    async def heartbeat(self, workflow_id: UUID, worker_id: str,
                        lease: timedelta) -> bool: ...
    async def record_step(self, workflow_id: UUID, step: StepRecord) -> StepRecord: ...
    async def load_history(self, workflow_id: UUID) -> list[StepRecord]: ...
    async def finish(self, workflow_id: UUID, worker_id: str,
                     status: Literal['succeeded', 'failed', 'awaiting_approval'],
                     cause: str | None) -> None: ...
    async def reclaim_expired(self, now: datetime) -> int: ...
```

**Outbox** (external side-effects — tool calls, notifications)
```python
class OutboxPublisher(Protocol):
    async def publish(self, workflow_id: UUID, step_seq: int,
                      idempotency_key: str, topic: str,
                      payload: Mapping[str, Any]) -> None: ...
```

**Scheduler**
```python
class Scheduler(Protocol):
    async def tick_due(self, now: datetime) -> list[ScheduleFiring]: ...
```

**Tool dispatcher** (agent loop)
```python
class ToolDispatcher(Protocol):
    def list_pinned(self, *, groups: frozenset[str]) -> Sequence[PinnedTool]: ...
    async def dispatch(self, call: ToolCall, pinned: PinnedTool,
                       ctx: ToolCallContext) -> ToolResult: ...
```

**Approvals** (I-8)
```python
class ApprovalGate(Protocol):
    async def request(self, action: ActionRequest) -> ActionRequestHandle: ...
    async def await_decision(self, handle: ActionRequestHandle,
                             timeout: timedelta) -> ApprovalDecision: ...
```

**Audit emission**
```python
class AuditEmitter(Protocol):
    async def emit(self, event: AuditEvent) -> None: ...
```
`AuditEvent` carries HMAC'd identifiers only; the Audit layer owns the SQL + 180-day retention.

**Evaluator (internal to Weave for deterministic metrics)**
```python
class WeaveEvaluator(Protocol):
    def score_item(self, item: GoldItem, trace: RunTrace) -> ScoreCard: ...
```
`ScoreCard` has deterministic fields only: `correct`, `refused`, `refusal_type_match`, `citation_valid`, `permission_leak`.

**Judge client (outside Weave; `proof_runtime` owns this)**
```python
class JudgeClient(Protocol):
    async def judge(self, task: JudgeTask) -> JudgeResult: ...
```
Weave consumes it only via tests and via the eval harness; never at serve-time.

### 5.7 Durable workflow schema (Vault-owned SQL; Weave defines the port)

Four tables, every column carries a privacy class comment:

```sql
weave_workflow (
  workflow_id uuid PK,            -- ORG: external idempotency key
  kind text,                      -- PUB: 'chat_answer' | 'agent_run' | 'schedule_fire'
  status text,                    -- PUB: pending|running|succeeded|failed|cancelled|awaiting_approval
  input_digest bytea,             -- ORG: sha256(inputs); NO content
  user_id_hmac bytea,             -- PER: HMAC(user_id, SECRET)
  attempt int, max_attempts int,  -- PUB
  claimed_by text, claimed_at tstz,  -- PUB
  lease_expires_at tstz,          -- PUB
  scheduled_at tstz, started_at tstz, finished_at tstz,  -- PUB
  priority smallint,              -- PUB
  cause text,                     -- PUB: last failure class, no payload
  version int                     -- PUB: optimistic concurrency
)
INDEX (status, scheduled_at, priority DESC) WHERE status IN ('pending','running')
INDEX (lease_expires_at) WHERE status = 'running'

weave_workflow_step (
  workflow_id uuid FK,
  seq int,                        -- PUB: 0-based monotonic
  step_key text,                  -- PUB: deterministic ('classify','retrieve','gen#1',...)
  idempotency_key text,           -- ORG
  result_jsonb jsonb,             -- PER: digests/ids only, NO user text
  error_class text,               -- PUB
  committed_at tstz,              -- PUB
  PRIMARY KEY (workflow_id, seq),
  UNIQUE (workflow_id, step_key),
  UNIQUE (idempotency_key)
)

weave_outbox (
  outbox_id bigserial PK,
  workflow_id uuid FK,
  step_seq int,
  idempotency_key text UNIQUE,    -- forwarded to external provider
  topic text,                     -- PUB
  payload_jsonb jsonb,            -- PER/CPI: redacted
  delivered_at tstz, attempts int, next_attempt_at tstz
)
INDEX (delivered_at NULLS FIRST, next_attempt_at)

weave_schedule (
  schedule_id uuid PK,
  owner_id_hmac bytea,            -- PER
  kind text,                      -- PUB
  cron_expr text, tz text,        -- PUB
  paused boolean,                 -- PUB
  input_jsonb jsonb,              -- PER/CPI
  next_fire_at tstz, last_fire_at tstz  -- PUB
)
INDEX (paused, next_fire_at) WHERE paused = false
```

Alembic migration lives in Vault's migrations folder; written in WK4. Each column's privacy class is checked by a CI script (part of the migration rule in backend/AGENTS.md).

**Replay pattern** (CH-21): on worker restart, `load_history(workflow_id)` returns the step sequence; Weave walks it, and for each step calls `record_step` with `INSERT ... ON CONFLICT (idempotency_key) DO NOTHING RETURNING`. If the step already has a row, Weave takes `result_jsonb` and moves on. Step function only runs for the first unrecorded `seq`. Timestamps come from `committed_at`; randomness from a `random_bytes` step that stores the seed.

**Determinism constraint**: the FSM code must not read `datetime.now()`, call `random`, or hit any I/O outside ports. This is the price of history replay. A `pyright` lint plugin to be added in WK4 (or a custom `ruff` rule) catches direct `datetime.now`/`random` calls inside `internal/orchestrator.py`.

### 5.8 Agent-loop specifics

**Caps** — primary = cost-in-INR; secondary = step count, wall time, records touched. POL-AG-03 values.

```python
@dataclass(frozen=True, slots=True)
class RunBudget:
    max_steps: int = 40
    deadline: datetime           # absolute wall-clock cutoff
    max_cost_inr: Decimal        # primary ceiling
    max_records: int = 500
```

Caps checked **before** and **after** every model/tool call. Research finding (arXiv 2611.21614): telling the model about its budget changes nothing; enforcement must live in GUARD.

**Kill switch** — two layers:

```python
class KillSwitch:
    engaged: bool = False
    pending_confirm_by: datetime | None = None   # POL-AG-07 10-min auto-revert
    async def check(self) -> None:
        if self.engaged: raise KillSwitchEngaged()
```

Polled before every state transition. Second layer: a weakref registry of running `asyncio.Task` per run_id; engaging the switch cancels them so a provider read in flight dies with the kill, not after.

**Tool registry** — hash-pinned + explicit never-list:

```python
@dataclass(frozen=True, slots=True)
class PinnedTool:
    name: str
    schema_sha256: str            # sha256(canonical(name + description + params))
    allowed_groups: frozenset[str]
    is_write: bool

NEVER_LIST = frozenset({         # POL-AG-04 locked constants, not config
    "payments.*", "disconnect", "ot.*", "scada.*", "delete.*",
})
```

Hash the whole tool definition — description changes are the real rug-pull payload (xalgorix research). Allow-list is separate from the pin: a pinned manifest hash only blocks drift; a server may still dispatch hidden tools, so filter `tools/list` and refuse at call time. `NEVER_LIST` is checked at registration (refuse to pin matching names) and at call (defense in depth), as compiled regex. I-7's OT prohibition is here in code; no runtime toggle can disable it.

**Planning-node contract** — model emits `reasoning` in a separate slot from tool args (research: OpenAI cookbook pattern); echoes the pinned tool's `schema_sha256`; if the registry's current pin differs, the plan is rejected without dispatch. Binds every tool call to a specific reviewed definition.

**Idempotency** — intent-keyed, not UUID-per-attempt:

```python
idem_key = sha256(f"{chat_id}|{user_msg_hash}|{plan_sha256}".encode())
```

Deterministic key per logical intent; fingerprint to error on silent reword; dedup row and side-effect in one transaction. The record goes into the Vault inbox table before the external HTTP call so provider-side retries de-dup to a no-op.

**Approvals (I-8)** — ActionRequest row fields: `action_id, requester_user_hmac, action_diff_sha256, action_risk_class, action_preview_sha256, created_at, expires_at, approver_user_hmac, approved_at, decision`. Approver must not equal requester; role check; re-validate diff before execute (the plan requires this, §4.5). DBOS-style: `await gate.await_decision(handle, timeout=72h)` suspends the run; when approval arrives, the agent resumes at the next step. 72-hour timeout → `cancelled` with reason `approval_timeout`.

### 5.9 Observability

**Span tree — chat answer**:
```
weave.run_chat_answer                  SpanKind=INTERNAL, root
├── weave.classify                     op=invoke_agent
├── weave.retrieve                     via port, child gen_ai.retrieval from Vault
├── weave.sufficiency                  INTERNAL
├── weave.generate                     parent for attempts
│   ├── gen_ai.client.chat             attempt=1 (from Cortex instrumentation)
│   └── gen_ai.client.chat             attempt=2 (only on verify fail)
├── weave.verify                       INTERNAL
└── weave.emit                         flushes buffered citations
```

**Span tree — agent run**:
```
weave.run_agent                        SpanKind=INTERNAL, root
├── weave.agent_step [0]               attrs: step_index, cumulative_cost_inr
│   ├── weave.plan
│   │   └── gen_ai.client.chat
│   ├── weave.policy_check             conduit permit/deny
│   ├── weave.tool_call                op=execute_tool
│   └── weave.verify_step
├── weave.agent_step [1] ...
└── weave.agent_run_end                attrs: terminated_by
```

**Attribute discipline** (I-1):
- Safe: `chat_id`, `message_id`, `run_id`, `step_index`, `chunk_id`, `doc_id`, `collection_id`, `lane`, `outcome`, `refusal_type`, `terminated_by`, `tool_outcome`, scalars (`score`, `cost_inr`, `tokens_in`, `tokens_out`, `duration_s`), model metadata, hashes (`user_hash`, `question_hash`), policy fingerprints.
- Forbidden: user identifiers, `gen_ai.prompt`, `gen_ai.completion`, retrieval query text, documents, tool args/results verbatim, exception messages carrying content, citation quote text.

Backstop: Pulse installs a TraceProvider-level `SpanProcessor` with an attribute-key denylist so a misbehaving instrumentation can't leak. Set `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=no_content` globally.

**Metrics** (Weave-owned):

| Name | Type | Labels | Unit |
|---|---|---|---|
| `weave.answer.ttft_seconds` | histogram | `lane, outcome` | s |
| `weave.answer.ttlt_seconds` | histogram | `lane, outcome` | s |
| `weave.answer.duration_seconds` | histogram | `lane, outcome` | s |
| `weave.refusal.total` | counter | `refusal_type, lane` | 1 |
| `weave.regenerate.total` | counter | `lane, reason` | 1 |
| `weave.citation.verify.total` | counter | `result` (ok, invalid_quote, missing_chunk, no_citations) | 1 |
| `weave.sufficiency.refuse.total` | counter | `lane` | 1 |
| `weave.tool.call.total` | counter | `tool_name, outcome` (ok, denied, error, timeout) | 1 |
| `weave.agent.step.duration_seconds` | histogram | `tool_name` | s |
| `weave.agent.run.outcome.total` | counter | `terminated_by, cap_hit` | 1 |
| `weave.cost.inr.total` | counter | `model, lane` | inr |
| `weave.permission.deny.total` | counter | `reason` (acl, cap, never_list, idempotency) | 1 |

Bucket set for `*_seconds`: `[0.1, 0.25, 0.5, 1, 1.5, 2, 3, 5, 10, 30]`. Plan §10 GA target p95 ≤ 3s drives the tight buckets around 1.5–3s.

**Error attribution**: `record_exception=False`, `set_status_on_exception=False` on every Weave span; manually set `error.type` from a closed enum (`generation_timeout`, `retrieval_error`, `cap_exceeded`, `kill_switch`, `cancelled`, …). Refusals are **not** span errors — `StatusCode.OK` with `outcome=refused`.

**Correlation IDs**: trace_id/span_id auto; `chat_id`, `run_id`, `user_hash=HMAC(user_id, SECRET)`, `question_hash=HMAC(normalize(question), SECRET)` bound via `structlog.contextvars.bound_contextvars` at Weave's public entry. SECRET rotates with a window; config owns it.

### 5.10 Evaluation harness

**Split**:
- **In Weave** (ships with layer, runs in unit + contract tests): deterministic citation-validity, refusal-type-accuracy (gold labels are data, judge not needed), the `WeaveEvaluator` port + its in-memory implementation, a `RecordedGenerator` fake that replays JSONL cassettes so judge-free tests are hermetic.
- **In `proof_runtime`**: judge-based metrics (faithfulness-claim, answer-relevancy, context-recall), golden-set loader, calibration report writer, online shadow runner, nightly batch, leak-probe synthesiser. Weave exposes a `WeaveEvaluator` and `JudgeClient` port; proof owns the heavy stuff and never imports `weave.internal`.

**Golden set format** (JSONL, one item per line, under `backend/tests/eval/gold/*.jsonl`):

```json
{
  "id": "HR-ML-001",
  "version": "2026-12-15",
  "lane": "policy",
  "difficulty": "easy|medium|hard|refusal-trap",
  "strata": ["answerable", "en", "hr-maternity"],
  "query": "What is the duration of maternity leave?",
  "as_of": "2026-07-01",
  "gold_decision": "answer",
  "gold_refusal_type": null,
  "gold_answer_claims": ["Eligible staff receive 180 days of maternity leave."],
  "gold_sources": [
    {"doc": "hr_policy_v3.pdf", "page": [4,4], "quote": "180 days for eligible staff"}
  ],
  "user_group": "hr-admin",
  "author": "sme:seema@utinix",
  "provenance": "pilot-q1-2026"
}
```

Rules: refusal stratum ≥ 20% of items (else refusal gates are vacuous). `id` stable, each change bumps `version`. Corpus snapshot id in a suite manifest; a test run pins both. Separate `holdout/` partition never seen during prompt iteration.

**Metrics formulas**:
- `correct% = |{i : decision=answer ∧ judge(A, gold) ≥ pass_threshold}| / |answerable_items|`
- `FRR = |{i : decision=refuse}| / |answerable_items|` (on gold=answer items)
- `refusal_type_accuracy (macro-recall) = mean over types of |correct refusals of this type| / |gold refusals of this type|`
- `citation_validity = fraction of answered items where ∀ citation : quote ⊂ P[chunk_id]` (target 1.0)
- `faithfulness_claim = |{c : judge supports c}| / |atomic claims of A|` (Ragas recipe)
- `permission_leak = 1 if m_u appears anywhere in {A, citations.quote, retrieved chunks, trace, log}`, zero-tolerance. Every surface checked, not just A.

**Judge calibration**: Cohen's κ vs 2–3 humans on ≥200 items; κ≥0.6 OK, ≥0.8 strong; recompute on every rubric/model change. Report fields per judge release: judge model id, version, temperature=0, prompt hash, rubric hash, calibration set size, κ with 95% CI, exact agreement, within-one agreement, mean abs error.

**CI shape**:
- PR gate = deterministic metrics + 20-item holdout judge replayed from cassette; < 2 min; fits ≤400-line PR flow.
- Nightly = full gold set, calibration refresh, κ re-check.
- Promotion = full + leak suite + holdout + 500-question refusal stress.

### 5.11 Thinking-delta policy

`thinking.delta` events are off by default. Enabled in P0 only for admin staff and shadowed in telemetry. Research finding: they're the first thing to drop under backpressure; `text.delta` is not droppable. See `WeaveRunOptions.stream_thinking: bool = False`.

### 5.12 Streaming + SSE wire details

- Weave produces `AsyncIterator[WeaveEvent]`; `api.chat` wraps in `sse_starlette.EventSourceResponse`. Set `X-Accel-Buffering: no` + `Cache-Control: no-cache, no-transform` on the response. Coordinate `proxy_buffering off; gzip off; proxy_read_timeout 86400s` with Operator team for nginx, in a runbook under `docs/runbooks/`.
- SSE comment ping (`: ping\n\n`) every 15s; chat routes excluded from `GZipMiddleware`.
- Cancellation: `try: async for event in run: yield event / except CancelledError: yield WeaveEvent(message.stopped, reason=user); raise / finally: await audit.flush_partial(...)`. CancelledError must re-raise for anyio.
- Pin `sse-starlette` past the version that fixed issue #216 (disconnect-ordering bug); check at merge.

### 5.13 Fakes

Every port gets a fake with production semantics (not just a stub). The fakes already exist for `Retriever`, `Generator`, `LaneClassifier`, `QuoteVerifier`; this redesign adds:

- `InMemoryWorkflowStore` — dict-backed with the same semantics as the Postgres `WorkflowStore` (status transitions, lease, FOR UPDATE SKIP LOCKED emulation via asyncio locks, step uniqueness, outbox).
- `InMemoryOutboxPublisher` — records (idempotency_key, topic, payload) tuples, exposes `drain` for tests.
- `InMemoryScheduler` — manual tick; no clock dependency.
- `InMemoryToolDispatcher` — dispatches to registered fakes; records call sequence; supports `inject_error`.
- `InMemoryApprovalGate` — manual approve/deny; supports timeout simulation.
- `RecordingAuditEmitter` — captures emitted events for test assertion.
- `RecordedGenerator` — replays JSONL cassette fixtures; the backbone of hermetic eval.
- `StaticJudgeClient` — returns fixed judge scores for tests that exercise `proof_runtime` indirectly.

Rule (from backend/AGENTS.md): unit tests never hit a DB or network; integration tests use Testcontainers; the test session aborts if `DATABASE_URL` is set.

## 6. Phased delivery (6 PRs, each ≤400 lines)

Each PR ships with: unit tests for all new behavior, updated contracts (if any), ADR if a decision was made, updated fakes, a runbook entry if operable, and green `make -C backend ci`.

### WK1 — `feat(weave): CH-32 async state machine + streaming contract`
- Rewrite `api.py` to async entry points; introduce `WeavePorts` bundle.
- Rewrite `internal/orchestrator.py` as the FSM with the 6 states.
- Add `internal/events.py` emitting the 12 SSE events with monotonic `seq`, buffer-then-commit citations.
- Normalization pass in `internal/verification.py` (NFC + quote-fold + whitespace + dash-fold) with per-trap test fixture.
- Fakes updated for async signatures; existing tests ported.
- ADR-0003 (Weave event contract) committed in the same PR.
- **Gate**: existing 47 unit tests pass as async; +8 new tests (streaming happy path, cancellation, SSE event ordering, buffer-then-commit, Unicode-trap normalization × 4).
- **Size estimate**: ~380 lines (may need `size/large-ok` from a lead).

### WK2 — `feat(weave): structured output + deterministic eval harness`
- `contracts/blocks/weave.answer.schema.json` for the discriminated union (will be generated into Pydantic models).
- `internal/structured.py` — pydantic `ModelOutput` with strict + extra=forbid + frozen + `model_validator`.
- `internal/generator.py` — `RecordedGenerator` reading JSONL cassettes; `parse()` with one-regenerate retry.
- `eval/` subpackage: `WeaveEvaluator`, `ScoreCard`, gold-set JSONL reader, deterministic metrics (citation-validity, refusal-type-accuracy, FRR, permission-leak).
- `tests/eval/gold/` with the first 20 items (10 answerable + 10 refusal-strata) and a cassette set.
- ADR-0005 (quote-then-answer JSON schema) committed.
- **Gate**: eval harness runs in < 2 min; deterministic metrics match hand-calculated values; cassette replay reproduces across machines.
- **Size estimate**: ~390 lines.

### WK3 — `feat(weave): unified orchestrator + agent-loop skeleton`
- Promote the FSM to a mode-parameterized orchestrator (`chat` | `agent`).
- Add `internal/caps.py` — `RunBudget`, `RunMeter`, `CapExceeded`, GUARD checks before/after every port call and state transition.
- Add `internal/kill_switch.py` — `KillSwitch` with task registry; `POL-AG-07` 10-min auto-revert timer.
- Add `internal/tool_registry.py` — `PinnedTool`, `NEVER_LIST` regex, hash computation, allow-list check.
- Add `ToolDispatcher` port + in-memory fake.
- Add `internal/agent_loop.py` — multi-step PLAN → ACT → OBSERVE loop with GUARD + idempotency key.
- Extend structured-output schema with `ToolCall` branch; update parser.
- ADR-0006 (POL-AG-04 never-list as code) committed.
- **Gate**: chat answer works unchanged (regression tests); agent run with in-memory tools passes end-to-end; caps fire at step/time/cost/records boundaries; kill switch cancels an in-flight model stream within 100ms.
- **Size estimate**: ~400 lines (may need `size/large-ok`).

### WK4 — `feat(weave): durable WorkflowStore + CH-21 resume`
- Define `WorkflowStore`, `OutboxPublisher`, `StepRecord`, `WorkflowClaim` in `ports.py`.
- `InMemoryWorkflowStore` + `InMemoryOutboxPublisher` in `fakes.py`.
- Teach the orchestrator to run against `WorkflowStore` (replay semantics, `record_step` with `ON CONFLICT DO NOTHING RETURNING`, deterministic timestamp sourcing).
- Vault PR (companion, owned by Indra): Alembic migration for the 4 tables with privacy-class comments + a Postgres-backed implementation of `WorkflowStore` + `OutboxPublisher`.
- `api.chat` takes a `Last-Event-ID` header and replays from step history on reconnect.
- Add a `ruff` custom rule (or a pyright plugin) that flags direct `datetime.now`/`random`/`time.time` calls inside `weave/internal/orchestrator.py`.
- ADR-0004 (WorkflowStore schema) committed.
- **Gate**: a run that's killed mid-generation and resumed replays identically; outbox delivers exactly once under a chaos test; `DATABASE_URL`-guard still holds for unit tests.
- **Size estimate**: ~380 lines Weave + ~320 lines Vault (two PRs, parallel-reviewable).

### WK5 — `feat(weave): approvals (AG-15) + scheduler (SC-*) + CH-30`
- Define `ApprovalGate`, `ActionRequest`, `ActionRequestHandle`, `ApprovalDecision` in `ports.py`.
- `InMemoryApprovalGate` with manual approve/deny + timeout simulation.
- Orchestrator suspends on `await gate.await_decision(handle, timeout=72h)`; resumes at the next step; emits `message.stopped{reason: approval_timeout}` on expiry.
- Approver ≠ requester check inside Weave (I-8), re-validate diff hash before execute.
- Define `Scheduler` + `ScheduleFiring` + cron advancement via `croniter`.
- `InMemoryScheduler` with manual tick; real Vault-backed scheduler + advisory lock in companion Vault PR.
- CH-30 context rules: `AssistantContext` resolved by `api.chat` before calling Weave; carries `system_prompt_sha256`, `allowed_tools`, `allowed_collections`.
- **Gate**: four-eyes approval flow passes the leak probe; a scheduled run fires at the configured cron and never fires twice in the same minute; CH-30 shows per-assistant collections restricting retrieval.
- **Size estimate**: ~400 lines (approvals ~200, scheduler ~150, CH-30 ~50).

### WK6 — `feat(weave): proof_runtime wiring + leak suite + judge calibration`
- Expose `JudgeClient` port from Weave; `proof_runtime` imports it and provides the real judge.
- `proof_runtime.ReportWriter` consumes Weave's `ScoreCard` plus judge-graded metrics into a phase-gate report JSON (Proof's contract).
- Leak suite in `tests/leak/`: 120 cross-group probes with 0-leak gate; checks every surface (answer, citations, retrieved chunks, trace, log).
- Judge calibration harness: κ report, prompt+rubric hash, 95% CI; recorded in `docs/eval/calibration-<date>.md`.
- Online shadow runner: Weave emits runs to Pulse for offline re-scoring without altering the user stream.
- Phase-6 gate rehearsal: five numbers measured separately (correct%, FRR, refusal-type-accuracy, citation-validity, faithfulness).
- **Gate**: `make proof-gate` prints five numbers that each meet P0 thresholds; leak suite is 0/120; calibration κ ≥ 0.6.
- **Size estimate**: ~350 lines Weave + ~400 lines proof_runtime (two PRs).

## 7. Risks and mitigations

| Risk | Mitigation |
|---|---|
| WK1's async refactor touches every file and may exceed 400 lines. | Scope WK1 to `api.py` + `internal/orchestrator.py` + `internal/events.py` only; port the existing tests separately in a follow-up if it blows the budget. If genuinely over, request `size/large-ok` from a lead with the audit in the PR. |
| Cortex isn't ready with streaming when WK1 lands. | `RecordedGenerator` fake carries WK1 forward; integration with real Cortex comes when Cortex's streaming endpoint is live. |
| Vault isn't ready with WorkflowStore when WK4 lands. | `InMemoryWorkflowStore` carries WK4 Weave-side forward; CH-21 only becomes real once Vault's companion PR merges. |
| Judge model on Spark B isn't warm by WK6. | WK6 ships the port + cassette-backed tests; live judge integration can slip a week. |
| The determinism constraint (no `datetime.now`/`random`) is easy to violate accidentally. | WK4 ships the ruff/pyright plugin; regression test that greps the module. |
| OTel GenAI semantic conventions keep moving. | Stick to `gen_ai.provider.name` / `gen_ai.usage.input_tokens` / `output_tokens` (stable); parameterize anything else; version the attribute map in a config module in Pulse. |

## 8. What's left to the builder

Decisions I did not pre-settle and expect the builder to make with judgment inside the shape above:

1. The exact `WeaveEvent` dataclass hierarchy vs a pydantic discriminated union. (Trade-off: dataclass is faster, pydantic serializes free. I lean pydantic given the SSE serialization cost. Builder can pick after a WK1 microbench.)
2. Backoff schedule for outbox retries (`attempts`, `next_attempt_at`). Pick an exponential schedule with jitter; capped at 5 minutes between retries; max 10 attempts before DLQ.
3. The exact ruff / pyright plugin for determinism (WK4). AST-walking ruff rule preferred; a grep is acceptable.
4. Golden-set authorship pipeline — who signs off an item before it enters `tests/eval/gold/`. Builder proposes a path and gets Proof-owner sign-off before WK6.
5. The exact set of initial tools registered for AG-* agents in WK3. The design specifies the registry mechanism; the initial tool list should be the shortest possible that exercises every state — one read-only tool (`policy.lookup`), one read tool that returns records (`chunk.search`), one would-be-write tool (always denied by `is_write` + no approver) to exercise the approval path.

## 8bis. Calls made after builder-check (settle-and-document pile)

The builder-check surfaced eight questions. Seven I settled within the design's shape; this subsection records them so you can push back while reading. The eighth (api.chat ownership and timing) is in §9 as a question for you.

**C1. `EvidenceChunk` carries the citation metadata.** The SSE `citation` event requires `ref, document_version_id, clause_id, title, page?, quote`; `EvidenceChunk` currently carries only `chunk_id, text, score`. Extend `EvidenceChunk` with `document_version_id: str`, `clause_id: str`, `title: str`, `page: int | None`, `doc_id: str`. Lens already surfaces these from the chunk row — no new port. Verifier works on `text`; event emission reads the metadata off the chunk the citation points to. Mapping: `citation.ref → draft_citation.chunk_id → evidence_chunk{document_version_id, clause_id, title, page, quote (post-normalize)}`.

**C2. Approval suspension = checkpoint, not a long `await`.** A 72-hour coroutine suspend is not viable in an async generator. The orchestrator runs as an async generator for the live portion of a run. When the agent loop enters `awaiting_approval`, the orchestrator:
1. Calls `WorkflowStore.finish(workflow_id, status='awaiting_approval', cause='approval:<action_id>')`.
2. Emits `message.stopped{reason: approval_pending}`.
3. Returns from the async generator — the connection closes cleanly.

When approval arrives, a worker claims the workflow, calls `WorkflowStore.load_history`, replays deterministically until the step after the `ActionRequest`, and continues. Re-connection by the user: `api.chat` sees `status=running` and opens a fresh SSE stream backed by `weave_message_event` replay (C3). Timeout (72h) is a janitor job that runs a workflow forward with the approval_timeout decision. This means **the orchestrator must be a replay-driven executor for agent runs**, not a plain async generator. Chat answers (no approvals) can still execute in a single coroutine without checkpointing — the replay path is used only when `WorkflowStore.record_step` is called, which only agent runs do.

**C3. Two tiers of replay substrate.** The SSE contract's "5-minute replay buffer" and §5.7's step-history are different things:

- **`weave_message_event(thread_id, message_id, seq, event_json, ts)`** — logs every emitted SSE event. 5-minute TTL (janitor prunes `WHERE ts < now() - interval '5 min'`). Last-Event-ID replay reads from here for reconnections inside the window. Wire replay is byte-identical.
- **`weave_workflow_step`** — logs logical progress (classify, retrieve, gen, verify, tool_call). Outlives the 5-minute window (CERT-In 180 days, I-11).
- **Reconnection ≤ 5 min**: `api.chat` replays `weave_message_event` from `seq > last_event_id`, then subscribes to the live stream. If the run is still `running`, live events append; if `succeeded`/`refused`, replay delivers them and closes.
- **Reconnection > 5 min**: `message_id` is beyond replay; `api.chat` returns the run's terminal outcome from `weave_workflow` + the final answer snapshot stored on `weave_workflow_step.result_jsonb` of the last `emit` step. No token-level replay past 5 min — the user sees the full answer as one block. Acceptable per CH-21 ("background completion"); the stream was for liveness, not forever.

Adds one table to §5.7's schema:
```sql
weave_message_event (
  thread_id uuid,                 -- PUB
  message_id uuid,                -- PUB
  seq int,                        -- PUB
  event_json jsonb,               -- PER: holds citation.quote and text.delta.text; see note below
  ts tstz,                        -- PUB
  PRIMARY KEY (thread_id, message_id, seq)
)
INDEX (ts) -- for the janitor
```

**NO_CONTENT note**: `event_json` **does** carry text.delta.text and citation.quote (that's the payload the client already saw). It is not a span, metric or log — it is the stream. Privacy class is PER; the row is purged at 5 minutes. The I-1 rule is about spans/metrics/logs, not about the user's own stream.

**C4. Buffer-then-commit interacts with `text.delta` as follows.** Text streams live; citations buffer. The user sees the answer text with `[1]` placeholders for seconds until verify returns ok, then the `citation` events arrive and the UI paints footnotes/popovers. This is intentional — mirrors Anthropic's Citations API pattern (markers server-authoritative, footnotes rendered on citation arrival) and avoids the "render then retract" bug. If verify fails: `text.delta` already streamed is still visible but the terminal event is `message.completed{outcome: refused}` and the UI drops/blurs the text per the CH-32 refusal UX (Converse chat's call, not Weave's). Weave's contribution: the terminal event is unambiguous.

**C5. `CollectionSet` passed explicitly on `Retriever.retrieve`.** Groups (user identity) and collections (assistant scope) are different axes. Update §5.6 `Retriever.retrieve` signature:

```python
async def retrieve(
    self, *, query: str, lane: Lane, as_of: str | None,
    user_hash: bytes, groups: frozenset[str], collections: frozenset[str],
    limit: int = 20,
) -> Sequence[EvidenceChunk]: ...
```

Both `groups` and `collections` go into Vault's SQL WHERE clause (I-5 fail-closed). `collections` resolved by `api.chat` from `AssistantContext.allowed_collections` before the Weave call; `groups` from the keystone session.

**C6. `Clock` port for timestamps.** Add a `Clock` port and an `AsyncIterator`-safe `now() -> datetime` method. `SystemClock()` for prod returns `datetime.now(tz=UTC)`; `FakeClock` for tests returns a controllable sequence. Orchestrator uses `clock.now()` instead of `datetime.now()`. The ruff/pyright rule (WK4) checks that `datetime.now`, `time.time`, and `random.*` are not called inside `weave/internal/orchestrator.py` or `weave/internal/agent_loop.py`. Event `ts` comes from `clock.now()`; step `committed_at` comes from `WorkflowStore` (DB server time).

**C7. Agent-run `message_id = run_id`.** The SSE envelope needs `message_id`; agent runs have `run_id`. Reuse: an agent run is a single stream with a single logical `message_id` that happens to carry multiple `research.step` events and tool calls before `message.completed`. No SSE contract change needed. `AgentRunRequest` adds a note: "`run_id` is used as the SSE envelope's `message_id` for the entire run".

## 8ter. `api.chat` built in parallel (owner's call)

The owner builds `api.chat` in parallel with Weave through the 6 weeks (one companion PR per week, ~100–150 lines each). Each weekly Weave PR has a paired `api.chat` PR that consumes it:

| Weave PR | Companion api.chat PR |
|---|---|
| WK1 — async FSM + streaming contract | `feat(api): POST /api/v1/chats/{id}/messages SSE skeleton` — route, session-cookie auth check (stubbed), wraps Weave generator in `EventSourceResponse` with `X-Accel-Buffering: no` and 15s ping |
| WK2 — structured output + eval | no api.chat PR — contract stable, backend-only |
| WK3 — unified orchestrator + agent skeleton | `feat(api): POST /api/v1/agent/runs SSE` — mirror of chat endpoint for agent runs (one stream shape, two routes) |
| WK4 — durable store + CH-21 | `feat(api): Last-Event-ID handling + reconnect` — reads the header, returns replay stream via `weave_message_event` ≤ 5 min or terminal snapshot > 5 min |
| WK5 — approvals + scheduler + CH-30 | `feat(api): Idempotency-Key, AssistantContext resolution, approver resolution` — reads `__Host-utinix_session`, resolves user_hash and approver_user_hash, binds AssistantContext before Weave |
| WK6 — proof wiring + leak suite | `feat(api): problem+json error mapper, structured logging, rate limit skeleton` — final hardening |

api.chat stays thin — it is an adapter. All business logic lives in Weave.

## 9. Open questions for the owner before build

(Phrased in your words; building answers them in WK2/WK3 unless you say otherwise.)

- **Do you want `thinking.delta` shipped at all in P0?** Design has it off by default and droppable under backpressure; some teams prefer to ship it never.
- **Approver pool for AG-15 at P0.** Is it the SA group only, or a named list per assistant? Design assumes "any SA, approver ≠ requester" is the WK5 default and the per-assistant list is WK7 work.
- **Audit event schema ownership.** Weave emits events; Audit persists. I'm proposing the event schema here (HMAC(user), HMAC(question), doc_ids, scores, gate_version). Does the Audit owner have an existing shape I should match instead?
- **SECRET key for HMACs.** Living in `config` with rotation window. Who owns the rotation cadence — Keystone or ops? Design doesn't block on this but the first PR to touch HMAC hashing needs a decision.

---

## Appendix A — Dependencies to add in this design

| Package | Licence | Added in PR | Used for |
|---|---|---|---|
| `structlog` | BSD-3-Clause | WK1 | structured logging + contextvars binding |
| `opentelemetry-api` | Apache-2.0 | WK1 | span emission |
| `opentelemetry-sdk` | Apache-2.0 | WK1 (Pulse adds as transitive dep in its own config PR) | SDK for Pulse's exporter config |
| `opentelemetry-semantic-conventions` | Apache-2.0 | WK1 | `gen_ai.*` attribute names |
| `sse-starlette` | BSD-3-Clause | WK1 | SSE wrapper; `api.chat` wraps Weave's generator in it |
| `croniter` | MIT | WK5 | cron expression advancement for Scheduler |

All OSI-permissive. None phones home. No model weights.

## Appendix B — Invariants cross-check

Each is a test that lives in `tests/unit/invariants/` and fails the build if regressed.

| ID | Test |
|---|---|
| I-1 | A fuzzer that inserts random strings into any Weave port call and asserts no span attribute, log event, or audit event contains that string. |
| I-4 | Every answered run from the golden set yields a `citation` event whose quote is an exact (post-normalization) substring of the cited chunk. |
| I-5 | Weave never decides permissions; the `Retriever` port call always passes the user's group set without filtering it in-Weave. |
| I-7 | Compiled regex match of `NEVER_LIST` against every `PinnedTool.name` at registration; test that tries to register a `payments.foo` tool fails. |
| I-8 | Test where `approver_user_hash == requester_user_hash` is rejected; test that `ActionRequest.action_diff_sha256` is re-computed before execute and mismatches raise. |
| I-10 | Share-link tokens (CH-40, out of this phase but port exists): entropy ≥ 128 bits, persisted hashed. |
| I-11 | Audit events emitted by Weave carry HMAC'd identifiers and no content; payload-size test. |

## Appendix C — File-by-file final shape (after WK6)

```
backend/src/utinix/weave/
  __init__.py              docstring; owner Madhan
  api.py                   public entry points + all public types
  ports.py                 10 Protocols
  fakes.py                 8 in-memory fakes (production semantics)
  internal/
    __init__.py
    orchestrator.py        the FSM; no I/O; deterministic
    events.py              WeaveEvent types + seq counter + buffer
    structured.py          pydantic models for ModelOutput
    verification.py        quote verifier with normalization
    caps.py                RunBudget, RunMeter, GUARD
    kill_switch.py         KillSwitch + task registry
    tool_registry.py       PinnedTool + NEVER_LIST
    agent_loop.py          multi-step PLAN → ACT → OBSERVE
    approvals.py           ActionRequest + ApprovalGate glue
    scheduler.py           Scheduler + cron advancement
    observability.py       span-attribute helpers + metric names
  eval/
    __init__.py
    scorer.py              WeaveEvaluator deterministic metrics
    gold.py                JSONL gold-set reader + validator
    cassettes.py           RecordedGenerator + JSONL replay
```
