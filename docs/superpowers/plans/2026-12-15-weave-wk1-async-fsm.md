# Weave WK1 — async FSM + streaming contract — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rewrite Weave as an async state machine that yields an `AsyncIterator[WeaveEvent]` conforming to the 12-event SSE union, with buffer-then-commit citations, deterministic normalization in the quote verifier, and a `Clock` port, so that `api.chat` can wrap it in `sse_starlette.EventSourceResponse` in a companion PR.

**Architecture:** One async state machine (`OrchestratorFSM`) with six states — CLASSIFY → RETRIEVE → SUFFICIENCY → GENERATE → VERIFY → FINAL/REFUSE — plus GUARD side-channel. Yields `WeaveEvent` instances built from a per-run monotonic `seq`. `citation` events are buffered until `QuoteVerifier.verify` succeeds. The agent-loop extension lands in WK3; this PR keeps chat-answer as a 1-step case with a single `GENERATE` call.

**Tech Stack:** Python 3.13 asyncio + anyio, Pydantic v2 (discriminated unions for events), pytest-asyncio, structlog (added in this PR). No LLM-SDK dependency; the `Generator` port stays a Protocol.

**Spec:** [docs/superpowers/specs/2026-12-15-weave-top-1-percent-design.md](../specs/2026-12-15-weave-top-1-percent-design.md) — WK1 row of §6, plus §5.1–5.6, 5.11, 5.12, 5.13 and §8bis C1/C4/C6.

## Global Constraints

- Python 3.13; pyright strict; ruff clean; import-linter walls pass.
- No new dependencies beyond `structlog` (BSD-3-Clause), `sse-starlette` (BSD-3-Clause). OTel deps wait for the observability PR.
- Unit tests never touch a network or a DB; `conftest.py` aborts the session if `DATABASE_URL` is set.
- `except Exception: pass`, bare `except`, `# type: ignore` without a reason, `print`, `logging.basicConfig` outside Pulse are all ruff errors — do not write them.
- PR must contain no `requests` import (banned); `httpx` allowed only in Cortex/Relay.
- Every port has a fake in `fakes.py` with production semantics.
- Weave never imports from `utinix.shield`, `utinix.lens`, `utinix.relay`, `utinix.cortex`, `utinix.keystone`, `utinix.vault.internal` — only ports.
- Invariants I-1 (NO_CONTENT in spans/logs), I-4 (verified citation or typed refusal), I-5 (permission in SQL, Weave never filters) remain enforced.
- SSE contract is authoritative: [contracts/sse/events.schema.json](../../../contracts/sse/events.schema.json). Every `WeaveEvent` the orchestrator yields must round-trip through that schema.

## Review Focus

Spec-implied inputs or failure modes that no task's happy-path test exercises, in order of damage. Each has a test pinned to the task that owns the code.

1. **SSE stream cancelled mid-generation** (client disconnect / kill switch) — the orchestrator must re-raise `CancelledError`, emit a terminal `message.stopped{reason}` and flush. Owner: Task 7 (orchestrator).
2. **Verify fails on second attempt** — regenerate-once then typed refusal; no `citation` event ever emitted. Owner: Task 7.
3. **`EvidenceChunk.score` all None** — sufficiency gate must be skipped (test-mode behavior), not refuse. Owner: Task 7.
4. **Unicode traps in quotes** (BOM, NBSP, curly apostrophe, en-dash) — one per-trap fixture; verifier accepts them after normalization. Owner: Task 4.
5. **`seq` monotonicity under concurrent `tg.start_soon`** — events emitted from overlapping classifier + retrieve must still have strictly increasing `seq`. Owner: Task 5.

---

## File Structure

- Create: `backend/src/utinix/weave/internal/events.py` — `WeaveEvent` discriminated union, `EventEmitter` with monotonic `seq`, buffer.
- Create: `backend/src/utinix/weave/internal/clock.py` — `Clock` protocol-owning module (protocol lives in ports.py, impls here).
- Create: `backend/src/utinix/weave/internal/fsm.py` — the new async FSM (replaces the body of `orchestrator.py`).
- Create: `backend/tests/unit/test_weave_events.py` — unit tests for the emitter.
- Create: `backend/tests/unit/test_weave_fsm.py` — async FSM behavior (cancellation, buffer-then-commit, regenerate, refusals).
- Create: `backend/tests/unit/fixtures/unicode_quotes.py` — the 4 per-trap fixtures.
- Create: `docs/adr/0018-weave-event-contract.md`.
- Modify: `backend/src/utinix/weave/api.py` — async `run_chat_answer`, `WeavePorts`, `ChatAnswerRequest`, `WeaveRunOptions`. The old sync `run_grounded_answer` is removed.
- Modify: `backend/src/utinix/weave/ports.py` — async `Retriever.retrieve`, `Generator.stream` + `Generator.parse`, `LaneClassifier.classify` async, `QuoteVerifier.verify` async, add `Clock` protocol, extend `Retriever.retrieve` with `collections` / `groups` / `user_hash`.
- Modify: `backend/src/utinix/weave/api.py` — extend `EvidenceChunk` with `document_version_id`, `clause_id`, `title`, `page`, `doc_id`.
- Modify: `backend/src/utinix/weave/fakes.py` — async versions; `FakeRetriever` ignores new fields safely; `FakeClock`.
- Modify: `backend/src/utinix/weave/internal/orchestrator.py` — becomes a one-line re-export of `fsm.run_chat_answer` for one release (deprecation note); or delete and point `api.py` at `fsm` directly. **Decision in Task 7.**
- Modify: `backend/src/utinix/weave/internal/verification.py` — add `normalize_for_verify(s: str) -> str`; `verify_citations` normalizes both sides.
- Modify: `backend/tests/unit/test_weave_verification.py`, `test_weave_orchestrator.py`, `test_weave_lane.py`, `test_weave_sufficiency.py` — port to async where needed; keep assertions unchanged.
- Modify: `backend/pyproject.toml` — add `structlog>=24.4`, `sse-starlette>=2.1` to dependencies; add both to the licence row.

---

### Task 1: Dependencies + ADR

**Files:**
- Modify: `backend/pyproject.toml`
- Create: `docs/adr/0018-weave-event-contract.md`

**Interfaces:**
- Produces: `structlog` + `sse-starlette` become importable.

- [ ] **Step 1: Add dependencies to pyproject.toml**

Under `[project].dependencies`, add two lines preserving sort order:
```toml
"structlog>=24.4",
"sse-starlette>=2.1",
```

- [ ] **Step 2: Run `uv sync` and verify lockfile updates**

Run: `cd backend && uv sync`
Expected: `uv.lock` updates; `uv run python -c "import structlog, sse_starlette; print('ok')"` prints `ok`.

- [ ] **Step 3: Write ADR-0003 `Weave event contract`**

Create `docs/adr/0018-weave-event-contract.md` following the template at `docs/adr/0000-template.md`. Status: Accepted. Date: 2026-12-15. Owner: Madhan. Content covers: the 12-event SSE union is authoritative; Weave produces `AsyncIterator[WeaveEvent]`; `seq` is per-connection monotonic; `message_id = run_id` for agent runs; `citation` events buffered until verify; `thinking.delta` off by default and droppable. One "Alternatives considered" row ("Hand-rolled per-event channel without a schema" — rejected; schema-first per contracts/README.md). One "Switch trigger" line.

- [ ] **Step 4: Commit**

```bash
git add backend/pyproject.toml backend/uv.lock docs/adr/0018-weave-event-contract.md
git commit -m "chore(weave): add structlog + sse-starlette deps; ADR-0003 event contract"
```

---

### Task 2: Extend `EvidenceChunk` with citation metadata (C1)

**Files:**
- Modify: `backend/src/utinix/weave/api.py`
- Test: `backend/tests/unit/test_weave_verification.py` (existing fixtures fill the new fields)

**Interfaces:**
- Produces: `EvidenceChunk(chunk_id, text, document_version_id, clause_id, title, doc_id, page, score)`. Only `chunk_id` and `text` are required.

- [ ] **Step 1: Write the failing test**

In `backend/tests/unit/test_weave_verification.py`, add at the top of the file:
```python
def test_evidence_chunk_carries_citation_metadata() -> None:
    chunk = EvidenceChunk(
        chunk_id="c1", text="Maternity leave is 180 days.",
        document_version_id="hr-v3", clause_id="§4.1",
        title="HR Policy v3", doc_id="doc_hr3", page=4, score=0.72,
    )
    assert chunk.document_version_id == "hr-v3"
    assert chunk.page == 4
```

- [ ] **Step 2: Run test, expect fail**

Run: `cd backend && uv run pytest tests/unit/test_weave_verification.py::test_evidence_chunk_carries_citation_metadata -v`
Expected: FAIL with `TypeError: __init__() got an unexpected keyword argument 'document_version_id'`.

- [ ] **Step 3: Extend the dataclass in `api.py`**

In `EvidenceChunk` add five fields after `text`:
```python
document_version_id: str = ""
clause_id: str = ""
title: str = ""
doc_id: str = ""
page: int | None = None
```
`score` already exists; keep it last.

- [ ] **Step 4: Run test, expect pass**

Run: `cd backend && uv run pytest tests/unit/test_weave_verification.py -v`
Expected: all pass (existing tests use `EvidenceChunk(chunk_id=..., text=...)` and the defaults keep them valid).

- [ ] **Step 5: Commit**

```bash
git add backend/src/utinix/weave/api.py backend/tests/unit/test_weave_verification.py
git commit -m "feat(weave): extend EvidenceChunk with citation metadata (doc version, clause, title, page)"
```

---

### Task 3: Add `Clock` port + `SystemClock` / `FakeClock` (C6)

**Files:**
- Create: `backend/src/utinix/weave/internal/clock.py`
- Modify: `backend/src/utinix/weave/ports.py`
- Modify: `backend/src/utinix/weave/fakes.py`
- Test: `backend/tests/unit/test_weave_clock.py`

**Interfaces:**
- Produces: `Clock` Protocol with `now() -> datetime`. `SystemClock()` returns `datetime.now(tz=UTC)`. `FakeClock(start: datetime)` returns a sequence; `advance(td: timedelta)` moves it forward.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/unit/test_weave_clock.py`:
```python
from datetime import UTC, datetime, timedelta
from utinix.weave.fakes import FakeClock
from utinix.weave.internal.clock import SystemClock

def test_system_clock_returns_utc_aware() -> None:
    now = SystemClock().now()
    assert now.tzinfo is not None

def test_fake_clock_starts_at_configured_time() -> None:
    start = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    clock = FakeClock(start=start)
    assert clock.now() == start

def test_fake_clock_advance() -> None:
    clock = FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC))
    clock.advance(timedelta(seconds=30))
    assert clock.now() == datetime(2026, 12, 15, 10, 0, 30, tzinfo=UTC)
```

- [ ] **Step 2: Run tests, expect fail**

Run: `cd backend && uv run pytest tests/unit/test_weave_clock.py -v`
Expected: `ImportError: cannot import name 'FakeClock'` and `SystemClock`.

- [ ] **Step 3: Add `Clock` Protocol to ports.py**

```python
@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime: ...
```

Import `from datetime import datetime` at top.

- [ ] **Step 4: Implement `SystemClock` in `internal/clock.py`**

New file. One class `SystemClock` with `now()` returning `datetime.now(tz=UTC)`. `__slots__ = ()`.

- [ ] **Step 5: Implement `FakeClock` in `fakes.py`**

`@dataclass(slots=True) class FakeClock:` with `_current: datetime` field (`init=False`), `start: datetime` init arg copied to `_current`. `now()` returns `_current`. `advance(td)` adds `td` to `_current`.

- [ ] **Step 6: Run tests, expect pass**

Run: `cd backend && uv run pytest tests/unit/test_weave_clock.py -v`
Expected: 3 pass.

- [ ] **Step 7: Commit**

```bash
git add backend/src/utinix/weave/ports.py backend/src/utinix/weave/internal/clock.py backend/src/utinix/weave/fakes.py backend/tests/unit/test_weave_clock.py
git commit -m "feat(weave): add Clock port with SystemClock and FakeClock"
```

---

### Task 4: Normalization in the quote verifier

**Files:**
- Modify: `backend/src/utinix/weave/internal/verification.py`
- Create: `backend/tests/unit/fixtures/unicode_quotes.py`
- Modify: `backend/tests/unit/test_weave_verification.py`

**Interfaces:**
- Produces: `normalize_for_verify(s: str) -> str` applying NFC + quote-fold + whitespace-collapse + dash-fold (case preserved). `verify_citations` calls it on both the quote and the chunk text before substring check.

- [ ] **Step 1: Add the 4 trap fixtures**

Create `backend/tests/unit/fixtures/unicode_quotes.py`:
```python
"""Fixtures per Unicode trap category for quote-verifier regression tests."""
from __future__ import annotations

BOM_CHUNK = "﻿Maternity leave is 180 days for eligible staff."
BOM_QUOTE = "180 days for eligible staff"

NBSP_CHUNK = "Maternity leave is 180 days for eligible staff."
NBSP_QUOTE = "180 days for eligible staff"

CURLY_CHUNK = "The “eligible staff” receive 180 days of maternity leave."
CURLY_QUOTE = 'The "eligible staff" receive 180 days of maternity leave.'

ENDASH_CHUNK = "Eligible staff — maternity leave – 180 days."
ENDASH_QUOTE = "Eligible staff - maternity leave - 180 days."
```

- [ ] **Step 2: Write the failing tests**

In `test_weave_verification.py`, add four tests (one per trap). Each builds one `EvidenceChunk` with `text=<CHUNK>`, one `Citation(ref=1, chunk_id="c1", quote=<QUOTE>)`, calls `verify_citations([citation], [chunk])` and asserts `.ok is True`. Use `from .fixtures.unicode_quotes import *` or an explicit import.

- [ ] **Step 3: Run tests, expect fail**

Run: `cd backend && uv run pytest tests/unit/test_weave_verification.py -v -k "unicode or bom or nbsp or curly or endash"`
Expected: 4 fail (quote not substring of chunk text pre-normalization).

- [ ] **Step 4: Implement `normalize_for_verify`**

In `internal/verification.py`, add:

```python
import unicodedata

_QUOTE_MAP = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "„": '"', "‚": "'"})
_DASH_MAP = str.maketrans({"–": "-", "—": "-", "−": "-"})
_BOM = "﻿"

def normalize_for_verify(s: str) -> str:
    out = unicodedata.normalize("NFC", s).replace(_BOM, "")
    out = out.translate(_QUOTE_MAP).translate(_DASH_MAP)
    out = " ".join(out.split())
    return out
```

Modify `verify_citations` to compute `chunk_text_n = normalize_for_verify(chunk.text)` and `quote_n = normalize_for_verify(citation.quote)` before the `quote_n in chunk_text_n` check. Preserve existing error-reason semantics.

- [ ] **Step 5: Run tests, expect pass**

Run: `cd backend && uv run pytest tests/unit/test_weave_verification.py -v`
Expected: all pass (10 total: 6 existing + 4 new).

- [ ] **Step 6: Commit**

```bash
git add backend/src/utinix/weave/internal/verification.py backend/tests/unit/test_weave_verification.py backend/tests/unit/fixtures/
git commit -m "feat(weave): NFC + quote/dash/whitespace normalization in quote verifier"
```

---

### Task 5: `WeaveEvent` discriminated union + `EventEmitter`

**Files:**
- Create: `backend/src/utinix/weave/internal/events.py`
- Create: `backend/tests/unit/test_weave_events.py`

**Interfaces:**
- Produces:
  - `WeaveEvent` = discriminated union of 12 pydantic models matching `contracts/sse/events.schema.json`. Each carries `type: Literal[...]`, `seq: int`, `message_id: UUID`, `ts: datetime`, plus its payload fields.
  - `class EventEmitter:` — constructed with `message_id: UUID` and `clock: Clock`. Methods:
    - `started(model_alias: str, assistant_id: str | None) -> WeaveEvent`
    - `text_delta(text: str) -> WeaveEvent`
    - `thinking_delta(summary: str) -> WeaveEvent`
    - `research_step(step: int, label: str) -> WeaveEvent`
    - `tool_started(call_id: str, tool: str, label: str) -> WeaveEvent`
    - `tool_finished(call_id: str, status: Literal["ok","denied","failed"]) -> WeaveEvent`
    - `citation(ref: int, document_version_id: str, clause_id: str, title: str, page: int | None, quote: str) -> WeaveEvent`
    - `heartbeat() -> WeaveEvent`
    - `message_completed(outcome: Literal["answered","partial","refused"], refusal_type: RefusalType | None, usage: dict[str, int] | None) -> WeaveEvent`
    - `message_stopped(reason: Literal["user","timeout","kill_switch"]) -> WeaveEvent`
    - `error(code: str, retry_after_s: int | None) -> WeaveEvent`
  - `CitationBuffer` — `add(ref, chunk_id, quote)`, `commit(evidence) -> list[CitationEvent]` applies normalization, `drop()` returns None.

- [ ] **Step 1: Write the failing emitter + seq tests**

Create `backend/tests/unit/test_weave_events.py` with these tests (names + assertions only; bodies trivial):
1. `test_emitter_produces_monotonic_seq` — call `started`, `text_delta`, `message_completed`; assert `seq` is `0, 1, 2`.
2. `test_emitter_ts_comes_from_clock` — `FakeClock` advancing by 1s per call; three events land at `start`, `+1s`, `+2s`.
3. `test_message_started_matches_sse_schema` — load `contracts/sse/events.schema.json` once with `jsonschema`; `WeaveEvent` serialized via `model_dump(mode="json")` validates against the appropriate `$ref` by `type` discriminator.
4. `test_citation_event_requires_document_metadata` — construction without `document_version_id` or `clause_id` or `title` raises `ValidationError`.
5. `test_citation_buffer_commit_normalizes_quote` — buffer accepts a draft citation with NBSP; after commit the emitted event's `quote` is the normalized form that matches the chunk.
6. `test_citation_buffer_drop_emits_nothing` — `drop()` then `commit` yields empty list.

- [ ] **Step 2: Run tests, expect fail (ImportError)**

Run: `cd backend && uv run pytest tests/unit/test_weave_events.py -v`
Expected: ImportError.

- [ ] **Step 3: Implement `WeaveEvent` + 12 variants**

Write `backend/src/utinix/weave/internal/events.py`. Each variant is a frozen pydantic BaseModel (`ConfigDict(extra="forbid", strict=True, frozen=True)`). Required fields exactly per `contracts/sse/events.schema.json`. `WeaveEvent = Annotated[MessageStarted | TextDelta | ThinkingDelta | ... | Error, Field(discriminator="type")]`. Field names on each variant match the schema: `type`, `seq`, `message_id`, `ts` always; variant-specific payload underneath.

- [ ] **Step 4: Implement `EventEmitter`**

Same file. `@dataclass(slots=True) class EventEmitter:` with `message_id: UUID`, `clock: Clock`, `_seq: int = 0` (init=False, default 0). Each helper method increments `_seq` and returns the corresponding `WeaveEvent` variant.

- [ ] **Step 5: Implement `CitationBuffer`**

Same file. `@dataclass(slots=True) class CitationBuffer:` with `_drafts: list[DraftCitation]`. `add(ref, chunk_id, quote)` appends. `commit(evidence_by_id: Mapping[str, EvidenceChunk], emitter: EventEmitter) -> list[WeaveEvent]` looks up each draft's chunk, calls `normalize_for_verify` on the quote, builds citation events. `drop()` clears `_drafts`.

- [ ] **Step 6: Run tests, expect pass**

Run: `cd backend && uv run pytest tests/unit/test_weave_events.py -v`
Expected: 6 pass.

- [ ] **Step 7: Commit**

```bash
git add backend/src/utinix/weave/internal/events.py backend/tests/unit/test_weave_events.py
git commit -m "feat(weave): WeaveEvent discriminated union, EventEmitter, CitationBuffer"
```

---

### Task 6: Convert ports + fakes to async

**Files:**
- Modify: `backend/src/utinix/weave/ports.py`
- Modify: `backend/src/utinix/weave/fakes.py`
- Modify: `backend/tests/unit/test_weave_verification.py`, `test_weave_orchestrator.py`, `test_weave_lane.py`, `test_weave_sufficiency.py` — await the fake methods.

**Interfaces:**
- Produces (final signatures):
  - `class LaneClassifier(Protocol): async def classify(self, query: str) -> LaneDecision: ...`
  - `class Retriever(Protocol): async def retrieve(self, *, query: str, lane: Lane, as_of: str | None, user_hash: bytes, groups: frozenset[str], collections: frozenset[str], limit: int = 20) -> Sequence[EvidenceChunk]: ...`
  - `class Generator(Protocol): def stream(self, *, query: str, evidence: Sequence[EvidenceChunk], lane: Lane, as_of: str | None, mode: Literal["chat","agent"], regenerate_hint: str | None = None) -> AsyncIterator[GenToken]: ...; async def parse(self, buffer: str) -> ModelOutput: ...`
    - For WK1 keep it simple: `FakeGenerator.stream` yields a sequence of `GenToken(kind="text", delta=..., done=False)` then one with `done=True`. `FakeGenerator.parse` returns a pre-seeded `ModelOutput`.
  - `class QuoteVerifier(Protocol): async def verify(self, citations, evidence) -> VerificationResult: ...`

- [ ] **Step 1: Define `GenToken` and `ModelOutput` stubs in `api.py`**

`ModelOutput` becomes the discriminated union from design §5.4. For WK1 we only need `Answered`/`Refused` (no `ToolCall`). Models follow §5.4 verbatim.

`GenToken` is a frozen dataclass: `kind: Literal["text","citation_hint","done"]`, `delta: str = ""`, `ref: int | None = None`, `chunk_id: str | None = None`, `quote: str | None = None`.

- [ ] **Step 2: Rewrite the `Retriever`, `Generator`, `LaneClassifier`, `QuoteVerifier` Protocols in `ports.py`**

Signatures above. Keep `Clock` from Task 3. Imports: `Lane`, `LaneDecision`, `EvidenceChunk`, `Citation`, `GenToken`, `ModelOutput` from `utinix.weave.api`; `Sequence`, `Literal` from stdlib typing; `AsyncIterator` from `collections.abc`.

- [ ] **Step 3: Update fakes**

- `FakeLaneClassifier.classify` becomes `async`.
- `FakeRetriever.retrieve` becomes `async` with the new keyword signature; ignores `user_hash`/`groups`/`collections` (returns pre-seeded chunks).
- `FakeGenerator`: replace `generate` with `stream` (async generator yielding preconfigured tokens) and `parse` (returns the pre-seeded `ModelOutput` matching the token sequence). `calls` counter increments once per `stream` entry.
- `FakeQuoteVerifier.verify` becomes `async def verify`.

- [ ] **Step 4: Port the existing tests to async**

Every call to `FakeRetriever(...).retrieve(...)`, `FakeGenerator(...).generate(...)`, etc., in `test_weave_verification.py`/`_orchestrator.py`/`_lane.py`/`_sufficiency.py` becomes an `await` inside an `async def test_*` function. The orchestrator tests will be rewritten in Task 7; for now, mark the four orchestrator / lane / sufficiency test files' top-level functions `async` and port call sites; existing assertions unchanged.

- [ ] **Step 5: Run the still-passing tests**

Run: `cd backend && uv run pytest tests/unit/test_weave_verification.py tests/unit/test_weave_clock.py tests/unit/test_weave_events.py -v`
Expected: all pass. The orchestrator / lane / sufficiency test files will fail until Task 7 ships; that is expected.

- [ ] **Step 6: Commit**

```bash
git add backend/src/utinix/weave/ports.py backend/src/utinix/weave/fakes.py backend/src/utinix/weave/api.py backend/tests/unit/
git commit -m "feat(weave): async Retriever/Generator/LaneClassifier/QuoteVerifier ports and fakes"
```

---

### Task 7: Async orchestrator FSM

**Files:**
- Create: `backend/src/utinix/weave/internal/fsm.py`
- Delete: `backend/src/utinix/weave/internal/orchestrator.py` (replaced)
- Modify: `backend/tests/unit/test_weave_orchestrator.py`, `test_weave_lane.py`, `test_weave_sufficiency.py` — rewrite to assert on event sequences.
- Create: `backend/tests/unit/test_weave_fsm.py` — new test file for Review-Focus items.

**Interfaces:**
- Produces: `async def run_chat_answer(*, request: ChatAnswerRequest, ports: WeavePorts) -> AsyncIterator[WeaveEvent]`.
- Transitions: CLASSIFY → (out_of_scope? REFUSE) → RETRIEVE → (empty? REFUSE) → SUFFICIENCY → (below? REFUSE) → GENERATE (stream tokens) → PARSE → VERIFY → (fail once) → REGENERATE → PARSE → VERIFY → (fail again? REFUSE) → FINAL.
- At FINAL: emit buffered `citation` events, then `message.completed{outcome: answered, refusal_type: null}`.
- At any REFUSE: emit `message.completed{outcome: refused, refusal_type}`, no citations.
- On `CancelledError`: emit `message.stopped{reason: user}` and re-raise.

- [ ] **Step 1: Write Review-Focus tests first**

Create `backend/tests/unit/test_weave_fsm.py`. Six async tests:
1. `test_fsm_cancel_mid_generation_emits_message_stopped` — tasks consume a few `text.delta` then cancel; assert the final event seen is `message.stopped{reason:"user"}` and `CancelledError` re-raised.
2. `test_fsm_regenerate_once_then_refuse_on_second_invalid` — `FakeGenerator` configured with two outputs that both fail verify; assert `message.completed{outcome:"refused", refusal_type:"not_found"}`, zero `citation` events ever emitted, `FakeGenerator` called twice.
3. `test_fsm_regenerate_then_answer` — first output fails, second succeeds; assert one `citation` event after both generations.
4. `test_fsm_skips_sufficiency_when_no_scores` — all `EvidenceChunk.score is None`; assert answered, no sufficiency refuse.
5. `test_fsm_seq_monotonic_through_overlap` — custom retriever that `await asyncio.sleep(0)` twice; assert `seq` is strictly increasing across the whole stream.
6. `test_fsm_out_of_scope_refuses_without_retrieval` — classifier returns `Lane.OUT_OF_SCOPE`; retriever's `retrieve` never called; refusal `out_of_scope`.

- [ ] **Step 2: Port the existing orchestrator/lane/sufficiency tests**

Rewrite `test_weave_orchestrator.py`, `test_weave_lane.py`, `test_weave_sufficiency.py` to consume the async iterator and assert on the event stream rather than a `RunResult`. Same scenarios, same outcomes; pattern:
```python
events = [e async for e in run_chat_answer(request=req, ports=ports)]
completed = events[-1]
assert isinstance(completed, MessageCompleted)
assert completed.outcome == "answered"
```
Drop the `test_run_grounded_answer_returns_verified_answer`-style assertions on `.decision`; introduce helpers `assert_answered(events)` / `assert_refused(events, refusal_type)` in a shared `tests/unit/_asserts.py`.

- [ ] **Step 3: Run the FSM test suite, expect fail**

Run: `cd backend && uv run pytest tests/unit/test_weave_fsm.py tests/unit/test_weave_orchestrator.py -v`
Expected: ImportError / failing because `fsm.run_chat_answer` doesn't exist.

- [ ] **Step 4: Implement the FSM**

Create `backend/src/utinix/weave/internal/fsm.py`. One async generator `run_chat_answer`. States implemented inline using `match`; GUARD is a closure that re-checks cancellation and (future) caps. Use `anyio.create_task_group` for classifier + retrieve overlap; abort on verify failure handled by a plain `if` after `generator.parse()`.

Outline (signatures, not full body):

```python
async def run_chat_answer(*, request: ChatAnswerRequest, ports: WeavePorts) -> AsyncIterator[WeaveEvent]:
    emitter = EventEmitter(message_id=request.message_id, clock=ports.clock)
    buffer = CitationBuffer()
    try:
        # CLASSIFY (or use override)
        lane, as_of = await _resolve_lane(request, ports)
        yield emitter.started(model_alias="reason", assistant_id=request.assistant_id)
        if lane in OUT_OF_SCOPE_LANES:
            yield emitter.message_completed(outcome="refused", refusal_type=RefusalType.OUT_OF_SCOPE, usage=None)
            return
        # RETRIEVE
        evidence = await ports.retriever.retrieve(...)
        if not evidence:
            yield emitter.message_completed(outcome="refused", refusal_type=RefusalType.NOT_FOUND, usage=None)
            return
        # SUFFICIENCY
        if not _retrieval_is_sufficient(evidence, request.sufficiency_threshold):
            yield emitter.message_completed(outcome="refused", refusal_type=RefusalType.NOT_FOUND, usage=None)
            return
        # GENERATE / REGENERATE loop (max attempts = 2)
        for attempt in range(2):
            buf = []
            async for tok in ports.generator.stream(query=request.query, evidence=evidence, lane=lane, as_of=as_of, mode="chat"):
                if tok.kind == "text":
                    buf.append(tok.delta)
                    yield emitter.text_delta(tok.delta)
                elif tok.kind == "citation_hint" and tok.ref is not None and tok.chunk_id is not None and tok.quote is not None:
                    buffer.add(tok.ref, tok.chunk_id, tok.quote)
                elif tok.kind == "done":
                    break
            model_output = await ports.generator.parse("".join(buf))
            match model_output.verdict:
                case Refused(refusal_type=rt):
                    yield emitter.message_completed(outcome="refused", refusal_type=rt, usage=None)
                    return
                case Answered():
                    citations = tuple(Citation(ref=q.ref if hasattr(q, "ref") else i+1, chunk_id=q.chunk_id, quote=q.text) for i, q in enumerate(model_output.verdict.quotes))
                    verdict = await ports.verifier.verify(citations, evidence)
                    if verdict.ok:
                        for ev in buffer.commit({c.chunk_id: c for c in evidence}, emitter):
                            yield ev
                        yield emitter.message_completed(outcome="answered", refusal_type=None, usage={"input_tokens": 0, "output_tokens": sum(len(s) for s in buf)})
                        return
                    buffer.drop()
                    # fall through to regenerate (only one retry)
        # both attempts failed verify
        yield emitter.message_completed(outcome="refused", refusal_type=RefusalType.NOT_FOUND, usage=None)
    except asyncio.CancelledError:
        yield emitter.message_stopped(reason="user")
        raise
```

- [ ] **Step 5: Run FSM test suite, expect pass**

Run: `cd backend && uv run pytest tests/unit/test_weave_fsm.py tests/unit/test_weave_orchestrator.py tests/unit/test_weave_lane.py tests/unit/test_weave_sufficiency.py -v`
Expected: all pass.

- [ ] **Step 6: Delete the old `orchestrator.py`**

Run: `cd backend && rm src/utinix/weave/internal/orchestrator.py`

- [ ] **Step 7: Commit**

```bash
git add -A backend/src/utinix/weave/internal/ backend/tests/unit/
git commit -m "feat(weave): async FSM producing AsyncIterator[WeaveEvent] with buffer-then-commit"
```

---

### Task 8: `api.py` public surface — `run_chat_answer` + `WeavePorts`

**Files:**
- Modify: `backend/src/utinix/weave/api.py`
- Modify: `backend/src/utinix/weave/__init__.py` — expose the public names.

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True, slots=True) class WeavePorts:` fields `classifier: LaneClassifier`, `retriever: Retriever`, `generator: Generator`, `verifier: QuoteVerifier`, `clock: Clock`.
  - `@dataclass(frozen=True, slots=True) class ChatAnswerRequest:` fields per design §5.1 (`message_id`, `chat_id`, `thread_id`, `query`, `lane_override`, `as_of_override`, `sufficiency_threshold`, `deadline_s`, `stream_thinking`, `assistant_id`).
  - `async def run_chat_answer(*, request: ChatAnswerRequest, ports: object) -> AsyncIterator[WeaveEvent]:` — thin wrapper doing `isinstance(ports, ...)` style structural check, delegates to `fsm.run_chat_answer`.
  - Removes the old `run_grounded_answer` and `decide_answer` public functions. `verify_citations` stays re-exported.

- [ ] **Step 1: Write the failing public-surface test**

Add to `backend/tests/unit/test_weave_api.py` (new file):
```python
async def test_run_chat_answer_yields_events() -> None:
    req = ChatAnswerRequest(message_id=uuid4(), chat_id=uuid4(), thread_id=uuid4(),
                            query="What is maternity leave?", lane_override=Lane.POLICY)
    ports = _wire_fakes(answer=good_answer())
    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert isinstance(events[0], MessageStarted)
    assert isinstance(events[-1], MessageCompleted)
    assert events[-1].outcome == "answered"
```
Helper `_wire_fakes` builds a `WeavePorts` with `FakeLaneClassifier`, `FakeRetriever`, `FakeGenerator`, `FakeQuoteVerifier`, `FakeClock`.

- [ ] **Step 2: Run, expect fail**

Run: `cd backend && uv run pytest tests/unit/test_weave_api.py -v`
Expected: ImportError.

- [ ] **Step 3: Implement `WeavePorts`, `ChatAnswerRequest`, async `run_chat_answer` in `api.py`**

Delete `run_grounded_answer`, `decide_answer` from `api.py`. Keep `verify_citations` re-exported for the eval harness. `run_chat_answer` delegates to `utinix.weave.internal.fsm.run_chat_answer`.

- [ ] **Step 4: Update `__init__.py`**

Export: `run_chat_answer, ChatAnswerRequest, WeavePorts, WeaveEvent (and 12 variants), Lane, LaneDecision, RefusalType, EvidenceChunk, Citation, GroundedAnswer, verify_citations, Clock`.

- [ ] **Step 5: Run full backend test suite, expect pass**

Run: `cd backend && uv run pytest tests/ -v`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add backend/src/utinix/weave/api.py backend/src/utinix/weave/__init__.py backend/tests/unit/test_weave_api.py
git commit -m "feat(weave): async run_chat_answer public entry with WeavePorts bundle"
```

---

### Task 9: Full backend CI + PR

**Files:** none new.

- [ ] **Step 1: Run ruff**

Run: `cd backend && uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!` and no reformat.

- [ ] **Step 2: Run pyright**

Run: `cd backend && uv run pyright`
Expected: `0 errors, 0 warnings, 0 informations`.

- [ ] **Step 3: Run pytest**

Run: `cd backend && uv run pytest tests/unit -v`
Expected: all pass. Count: baseline 47 + task 2 (1) + task 3 (3) + task 4 (4) + task 5 (6) + task 7 (6) + task 8 (1) = **68 tests**.

- [ ] **Step 4: Run import-linter**

Run: `cd backend && uv run lint-imports`
Expected: `Contracts: 3 kept, 0 broken.`

- [ ] **Step 5: Verify no forbidden imports**

Run: `cd backend && uv run python -c "import utinix.weave; import utinix.weave.fakes; import utinix.weave.ports; print('ok')"` and grep: `grep -rE 'httpx|sqlalchemy|psycopg|requests|logging\\.basicConfig|print\\(' src/utinix/weave/ || echo clean`
Expected: `clean`.

- [ ] **Step 6: Open PR**

The design doc was committed in Task 1; the ADR too. Push the branch and open the PR.

```bash
git push -u origin feat/CH-32-weave-orchestrator
gh pr create --title "feat(weave): CH-32 async FSM + streaming event contract (WK1)" --body "$(cat <<'EOF'
## Summary

- Rewrites Weave as an async state machine producing `AsyncIterator[WeaveEvent]` matching `contracts/sse/events.schema.json`.
- `citation` events are buffered until `QuoteVerifier.verify` succeeds (invariant I-4 preserved; "render then retract" avoided).
- Quote verifier normalizes NFC + curly-quotes + whitespace + en/em-dashes before substring check (closes the 20%-false-refusal gap).
- Adds `Clock` port, async `Retriever`/`Generator`/`LaneClassifier`/`QuoteVerifier` protocols, async fakes.
- Extends `EvidenceChunk` with citation metadata required by the SSE `citation` event.
- Adds structlog + sse-starlette (both BSD-3-Clause).
- ADR-0003 (Weave event contract) committed.
- Design doc: `docs/superpowers/specs/2026-12-15-weave-top-1-percent-design.md`.

## Test plan

- [ ] `make -C backend ci` green locally: ruff, pyright strict, 68 unit tests, import-linter 3/3.
- [ ] Unicode-trap suite passes: BOM, NBSP, curly quotes, en-dash.
- [ ] Cancellation mid-stream emits `message.stopped{user}` and re-raises.
- [ ] Regenerate-once-then-refuse holds; no `citation` events ever emitted on failure.
- [ ] `seq` strictly monotonic across overlapping async waits.
- [ ] Companion `api.chat` PR tracked as #TBD (SSE skeleton).

Size note: `size/large-ok` requested — WK1 of the design doc explicitly flags this PR as ~380 lines excluding generated files/fixtures.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
EOF
)" --draft
```

- [ ] **Step 7: Verify PR**

Run: `gh pr view --json url,title,state,isDraft` and confirm fields look right. Print the URL to the user.

---

## Self-review notes (recorded before execution)

- **Spec coverage.** Every element of the design doc's WK1 row is in one of Tasks 1–9. The rest of the design (WK2–WK6) is explicitly deferred.
- **Step scan.** Each step is one action; no "add validation" or "handle edge cases"; code blocks appear only for the normalization table, the FSM outline (chosen because the sequence of state transitions is not fully implied by signatures), and the `GenToken` shape.
- **Type consistency.** `Lane`, `LaneDecision`, `RefusalType`, `EvidenceChunk`, `Citation`, `VerificationResult`, `WeaveEvent`, `WeavePorts`, `ChatAnswerRequest`, `Clock` names are used consistently across tasks.
- **Review Focus.** Five likely bites, each tested in Task 7 (cancellation, regenerate-fail, score-None, Unicode traps in Task 4, seq monotonicity).
- **Proportion.** Design doc is ~700 lines; this plan is ~550. A bit under is right — the plan codifies decisions, not bodies.
