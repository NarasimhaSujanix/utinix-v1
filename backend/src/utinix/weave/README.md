# Weave (`backend/src/utinix/weave`)

Owner: **Madhan** · Team: `@SujanixPvtLtd/weave` · Also owns `api/`, `agents/`, `notify/`, `contracts/` (Python) and co-owns `contracts/openapi`, `contracts/sse`

The answer engine and the HTTP/SSE surface. Weave orchestrates one answer: it never decides
permissions (Vault does), never calls a model server directly (Cortex does), and never masks
text itself (Shield does).

## Where you work

- `weave/` pipeline, `api/` routes and the composition root, `contracts/` generated Python types.
- Never: SQL, `httpx`, model URLs, building a `Principal` from request data.

## Ports

| Direction | Port | Provided by |
|---|---|---|
| consumes | `RetrievalPort.retrieve(principal, text, as_of)` | Vault (Indra) |
| consumes | rerank + pack (`lens` port) | Lens (Narashimha) |
| consumes | `ChatModelPort.stream(alias: ChatAlias, messages, *, output: OutputSchema \| None = None, max_tokens: int \| None = None)` and `complete(...)` with the same arguments | Cortex (Lourdu Raju) via Conduit |
| consumes | `shield.mask`, `shield.check_input`, `shield.check_output` | Shield (Kartick) |
| consumes | `keystone.current_user()` | Keystone (Rajesh) |
| offers | `/api/v1` chat endpoints and the SSE stream | to Converse chat (Ajith) |

## P0 scope

- **CH-19** Streaming pipeline (L): SSE `message.started`, `text.delta`, `citation`, `message.completed`, `heartbeat`, stop within 1 s, resume from `Last-Event-ID`
- **CH-32** Grounded citations and won't-guess (L): structured quote-then-answer, exact-span quote verifier, sufficiency check, regenerate once, three typed refusals
- **CH-20** Stop, **CH-35** Chat not found; feedback and chat-list endpoints
- Lane classification and **as-of** date detection ("what was the policy in 2024?")
- Flows **EX-01** and **EX-07** end to end

## P0 build order (with WS1)

| Day | Build |
|---|---|
| 1 | Contracts merged: OpenAPI chat/admin stubs, SSE schema, P0 block schemas |
| 2–4 | Pipeline skeleton against fakes; lane + as-of; quote-then-answer JSON schema with Cortex |
| 5 | Chat endpoint + SSE stream (start, delta, citation, completed, heartbeat, stop) |
| 6 | Quote verifier, sufficiency, regenerate once, 3 refusal types; Idempotency-Key, problem+json |
| 7–8 | Admin API surface for collections, documents, gate, request log; contract tests green |
| 9–10 | Hardening: timeouts, 429 load shed at 32 generations; tune on the golden set |

## Invariants you own

I-4 (no verified quote → typed refusal, never a guess), I-2 at the API edge (no `user_id` in any schema).

## Done for P0

Citation validity 100%; refusal-type accuracy ≥90%; EX-01 cites C-17/2025 and never the superseded
clause; EX-07 refuses with the closest clause; contract tests pass for every P0 endpoint and event.

## First tasks

1. Contract PR: P0 chat endpoints in `contracts/openapi/chat.yaml` (review: Ajith).
2. Define `weave/ports.py` for what Weave needs from Lens and Shield; agree with Narashimha and Kartick.
3. Spec CH-32 on its issue: the JSON schema for `{quotes[], answer, refs[]}` and the verifier rules.
