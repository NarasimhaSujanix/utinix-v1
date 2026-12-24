# Block type catalogue — scaffold index

This directory holds one JSON Schema per `block_type` the SSE stream may emit
inside a `block` event. The SPA renderer dispatches on `type` and renders a
typed React tree; **nothing is ever rendered as HTML** (MR-37 + invariant: no
model-supplied HTML).

## What's schemad here (P0 + the mock set this scaffold uses)

| File | Owner | Status |
|---|---|---|
| `paragraph.schema.json` | Weave | P0 |
| `list.schema.json` | Weave | P0 |
| `heading.schema.json` | Weave | P0 |
| `table.schema.json` | Weave | P0 |
| `code.schema.json` | Weave | P0 |
| `callout.schema.json` | Weave | P0 |
| `source-chips.schema.json` | Weave | P0 (I-4 citation surface) |
| `notice.schema.json` | Shield | P0 (guard/error) |
| `status-line.schema.json` | Weave | P0 |
| `action.schema.json` | Weave + Conduit | stream carries state transitions via `block.update`-ish patch; see §Action |
| `followups.schema.json` | Weave | ships as a `block` event with this type — see §Followups |
| `art.schema.json` | Weave + Vault | P1, behind the `artifacts` capability ([ADR 0029](../../docs/adr/0029-artifacts-behind-a-capability-flag.md)) |

## Not yet schemad (used by the mock SSE stream and the chat UI; need schemas before P1)

`draft`, `chart`, `kpis`, `file`, `check`, `quote`, `compare`,
`timeline`, `ask`, `kv`, `trans`, `email`, `diff`, `math`, `details`, `run`,
`photo`, `flow`, `agentplan`.

Each should be added as `<block-type>.schema.json` and keep this catalogue in
sync. Field shapes for each are documented in
[`docs/plans/04-chat-api-inventory.md`](../../docs/plans/04-chat-api-inventory.md)
§15.

## Action

Action cards are `block` events whose `state` starts as `pending`. Approval or
cancellation DOES NOT ride on an SSE event (the SSE union is frozen). Instead
the client calls `POST /messages/:mid/actions/:idx:approve|:cancel` (see the
OpenAPI contract). The server then emits a fresh `block` event for the same
`idx` with `state: 'busy'` → `'done'` / `'cancelled'` so clients that
reconnect or re-render still see a consistent card.

## Followups

Chip row delivered as a single `block` event with `block_type: 'followups'`.
Introducing it as a block (not a new SSE event) keeps the 12-event union in
`contracts/sse/events.schema.json` intact.

## Rule of thumb for new block types

Prefer adding a block type over widening the SSE union. The SPA fallback
component (`UnknownBlockFallback`) renders a safe notice when a client sees
a type it doesn't know yet (MR-37), so blocks can land in a forward-compatible
way.
