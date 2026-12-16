# Converse chat (`web/chat`)

Owner: **Ajith** · Team: `@SujanixPvtLtd/converse-chat` · Co-owns `web/shared/` and `web/design/` with Joel

The staff chat app: sign in, ask, watch the cited answer stream in, open the source clause.
Static React 19 + Vite bundle; no Node server in production.

## Where you work

- `web/chat/` (yours), `web/shared/` (SSE client, block renderers, generated API client), `web/design/` (tokens).
- Never: backend code, hand-written `fetch` to `/api`, `localStorage`/`sessionStorage`, `dangerouslySetInnerHTML`.

## What you consume

| From | What | Until it lands |
|---|---|---|
| `contracts/openapi/chat.yaml` (Weave) | `/api/v1` endpoints | Prism mock: `make mock-api` |
| `contracts/sse/events.schema.json` (Weave) | 12 SSE events, resume by `Last-Event-ID` | Replay recorded event files |
| `contracts/blocks/` (Weave) | 29 block types; unknown → safe fallback | P0 set: paragraph, list, source chips, notice, status |
| Keystone (Rajesh) | BFF session cookie; SSO redirect | Mock 401 → redirect to `/login` |

## P0 scope (47 chat features, plan 03 §7.1)

- **Shell:** SH-01, 02, 03, 05, 06, 08, 12, 13, 24, 25, 31, 32, 33, 34, 36, 37, 39
- **Chat:** CH-01 Composer, CH-02 Send/Stop, CH-17, CH-18, CH-19 Streaming (L), CH-20 Stop, CH-25/26 Feedback, CH-35, CH-51
- **Rendering:** MR-01, 02, 03, 05, 06, 13 Source chips, 14 Source drawer, 30, 35, 37 Unknown-block fallback, 38 Multilingual
- **Other:** ST-29 Privacy callout; the UI side of EX-01, EX-07, EX-19

## P0 build order

| Day | Build |
|---|---|
| 1 | Design tokens frozen; app shell (SH-01/02/24) |
| 2 | SSO sign-in/out (SH-13), account menu |
| 3 | Composer, send/stop, new chat (CH-01/02/17/20) |
| 4 | SSE client with `Last-Event-ID` resume; streaming (CH-19) |
| 5 | Message frame, paragraphs, lists, steps (MR-01..06) |
| 6 | Source chips and drawer (MR-13/14), notices (MR-30/35/37) |
| 7 | Feedback (CH-25/26), privacy callout (ST-29) |
| 8 | Chat list, not-found, relative time (CH-35/51) |
| 9 | axe pass; self-hosted Noto fonts |
| 10 | Demo |

## Invariants you enforce

I-3 (no web storage for tokens or data; ESLint blocks it), I-4 (citations only from `citation` events),
model HTML never rendered, hidden-not-mocked capabilities (DNR-06), no Google Fonts (DNR-103).

## Done for P0

Demo script steps 4–9 run in the browser: EX-01 cites C-17/2025 in the drawer; EX-07 shows "won't guess";
EX-19 shows masked values; Stop ends within 1 s; reload mid-stream resumes. axe: zero serious violations.

## First tasks

1. Open issues for SH-01, SH-13, CH-19 from the feature template.
2. Agree the P0 block schemas with Madhan (contract PR to `contracts/blocks/`).
3. Generate the TS client into `web/shared/src/api/generated/` (with Joel) and wire the Prism mock.
