# 0018. Weave event contract

- Status: Accepted
- Date: 2026-12-15
- Owner: Weave (Madhan)
- Reviewers: Converse chat, api.chat consumer

## Context

Plan §4.4 pins the chat answer path and §4.5 pins the agent action path through Weave. Both must stream to the browser as Server-Sent Events, with `seq`-based `Last-Event-ID` resume, a 15-second ping, a 5-minute replay buffer, and the 12-event union already specified in `contracts/sse/events.schema.json`. The CH-32 sync prototype returned a `RunResult` and had no place to hang `text.delta`, no `citation` emission point separate from the final answer, and no way to express cancellation. Shipping that shape would set a sync contract that `api.chat` and Converse would compile against, forcing a rewrite when CH-19 streaming lands. The design doc (`docs/superpowers/specs/2026-12-15-weave-top-1-percent-design.md`, §5.1–5.3) resolves this by making the stream itself the public contract.

## Decision

Weave's public entry is `async def run_chat_answer(...) -> AsyncIterator[WeaveEvent]` (and symmetrically `run_agent`). `WeaveEvent` is a Pydantic v2 discriminated union of the 12 variants in `contracts/sse/events.schema.json`, with `type`, `seq`, `message_id`, `ts` on every variant. `seq` is a per-connection monotonic integer sourced from an `EventEmitter` owned by the run. For agent runs, the SSE envelope's `message_id` is the agent's `run_id` — no SSE contract change. `citation` events are buffered by Weave and emitted only after `QuoteVerifier.verify` returns ok on the full accumulated text — the "render then retract" bug is avoided and invariant I-4 is preserved end-to-end. `thinking.delta` is off by default and droppable under backpressure; `text.delta` is non-droppable. Cancellation (`asyncio.CancelledError`) propagates: the orchestrator emits `message.stopped{reason}` in a `try/finally` and re-raises so `anyio` TaskGroups unwind correctly. `api.chat` wraps the iterator in `sse_starlette.EventSourceResponse` with `X-Accel-Buffering: no`, pings every 15 s.

## Alternatives considered

| Option | Why not |
|---|---|
| Hand-rolled per-event channel without a schema | Loses the `contracts/`-first invariant; every client (Converse, admin, mobile) would hand-write its own parser; no `oasdiff`/schema-diff safety for breaking changes |
| Synchronous `RunResult` with a separate "stream renderer" | Doubles the surface; the stream and the final result drift; keeping citations consistent with answer text becomes an application-layer concern |
| Server-assigned UUIDv7 per event in place of `seq` | Cannot be used for `Last-Event-ID` ordering by number; Vercel AI SDK and Anthropic's own streaming both use a monotonic integer id |
| LangGraph for the event graph | Plan §4.2 reserves LangGraph as a library-only fallback; this contract is small enough that framework overhead loses |

## Switch trigger

The 12-event union is the source of truth; add a 13th only through a `contracts/sse/events.schema.json` PR labelled `breaking` with its own ADR. A measurable trigger to revisit this ADR itself: `Last-Event-ID` resume shows >1% out-of-order or lost events on a staging p95 TTLT run, or Converse maintainers report they cannot keep up with `text.delta` at p95 generation rates without dropping frames.

## Consequences

Easier: the event stream is the only contract; `api.chat` is a thin adapter, not business logic. CH-21 reconnect (WK4) has a stable substrate — just replay from `weave_message_event` by `seq`. Observability is uniform — every event carries `message_id`/`seq`/`ts` for correlation.

Harder: the FSM must thread `seq` through every emission point and cancel-safely flush on `CancelledError`. Tests need `FakeClock` so `ts` stays deterministic. The `citation` buffer is subtle — forgetting to call `drop()` on verify failure would leak unverified citations.

Must verify: (a) a run that cancels mid-generation emits exactly one `message.stopped` and no stray events after; (b) `seq` is strictly increasing across overlapping `anyio.create_task_group` branches; (c) buffered citations never reach the wire when verify fails; (d) `curl -N` smoke test confirms no nginx buffering between browser and api.chat.
