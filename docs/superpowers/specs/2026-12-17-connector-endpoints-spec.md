# Spec: connector endpoints (#170) — Conduit/Relay slice

- Date: 2026-12-17
- Issue: https://github.com/SujanixPvtLtd/utinix-v1/issues/170 (`feat(conduit): accept converse connectors endpoints`, phase/P2, labels area/conduit + area/relay)
- ADR: [0025 Connector token storage and revocation](../../adr/0025-connector-token-storage.md) (Proposed — must be Accepted before coding)
- Status: DRAFT — blocked items listed at the bottom; nothing here is pushed.

## 1. What the issue asks for

Connector management endpoints for the chat SPA, with:

- each endpoint matching the fake handler shape (`web/chat/src/mocks/handlers/connectors.ts`)
- tokens stored encrypted at rest (KMS decision → ADR 0025)
- revoke invalidates the stored token immediately
- an audit row per connect/disconnect/revoke
- invariants I-1 (no credentials in logs), I-3 (no tokens in localStorage; BFF cookie only),
  I-8 (connect/disconnect/revoke as ActionRequest where shared data is affected)

Ownership per the issue: **Conduit** owns the AI-gateway side for connector tool calls; **Relay**
owns the actual outbound HTTP (httpx wall: only cortex + relay).

## 2. Endpoint mapping — issue vs contract vs fake (MISMATCH found)

| #170 lists | `contracts/openapi/chat.yaml` has | fake handler has | verdict |
|---|---|---|---|
| `GET /connectors/:id` | `GET /api/v1/connectors/{id}` | yes | matches |
| `POST /connectors` | `POST /api/v1/connectors` (createCustomConnector) | yes | matches |
| `PATCH /connectors/:id/tools/:tool` | `PATCH /api/v1/connectors/{id}/tools/{toolKey}` | yes | matches |
| `POST /connectors/:id:connect` | `POST .../{id}:connect` | yes | matches |
| `POST /connectors/:id:disconnect` | `POST .../{id}:disconnect` | yes | matches |
| `POST /connectors/:id:reauth` | **missing** | **missing** | contract PR needed (additive) |
| `POST /connectors/:id:refresh` | **missing** | **missing** | contract PR needed (additive) |
| `POST /connectors/:id:revoke` | **missing** | **missing** | contract PR needed (additive) |
| — | `POST .../{id}:reconnect` | yes | in contract+fake, not in #170's list |
| — | `GET /api/v1/connectors` (list) | served by `resources.ts` | in contract, not in #170's list |

Rules that follow (AGENTS.md "Contracts first"): the contract is the source of truth; adding the
three missing actions is **non-breaking** but still needs contract → regenerate → fake update →
implement, in that order. The issue's acceptance criterion ("matches the fake handler shape") must
be read together with the contract; the fake and the contract currently agree with each other and
disagree with the issue on reauth/refresh/revoke vs reconnect.

## 3. Current state of each layer (verified on main `b93f929`)

| Layer | State | Relevance |
|---|---|---|
| `contracts/openapi/chat.yaml` | connector endpoints defined (7 paths, `Connector` + `CustomConnectorCreate` schemas) | source of truth; needs the 3 additive actions |
| `web/chat` SPA + msw fake | full mock UX exists (`data/connectors.ts`: 12 connectors, tools, policies incl. `blockedByAdmin`) | defines the response shapes the backend must match |
| `backend/src/utinix/api/` | weave-owned (CODEOWNERS); chat + ingestion routers exist; **no connector router** | endpoint home; coordinate with Weave team |
| `backend/src/utinix/relay/` | README only — ingestion-focused (upload, SMB); "only module with connector SDKs"; **no ports.py yet** | outbound HTTP + SDKs for tool calls |
| `backend/src/utinix/conduit/` | P0 merged (PR #35): admission gateway for model calls | tool-policy enforcement point for tool calls (ADR 0012 shape) |
| Vault `integration` schema | SCHEMA.md plans `connector`, `connection`, `sync_cursor` (P1) — **not built** | token/connection storage home (ADR 0025) |
| Audit | `audit.audit_event` hash chain + `VaultAuditSink` pattern live | reuse for lifecycle audit rows |
| ActionRequest (I-8) | **does not exist** in backend/migrations | acceptance criterion 4 dependency / lead decision |
| Encryption | ADR 0013 rule 4: RST columns, envelope encryption, per-org data key; CNPG secrets | reused by ADR 0025 for token columns |

## 4. Acceptance criteria → tests (planned)

| Criterion | Test |
|---|---|
| endpoints match contract/fake shape | `tests/contract/` — every path, method, status (201/200/204/404), body schema against regenerated client + SSE/JSON schemas |
| tokens encrypted at rest | `tests/integration/` — insert a connection row, read raw column: ciphertext only; decrypt round-trip with the org DEK; migration test asserts privacy-class comment `RST` on token columns |
| revoke invalidates immediately | `tests/integration/` — revoke during an in-flight generation: next tool-call admission fails closed (epoch bump); no cached token survives; `tests/leak/` probe: revoked user's connector unreachable across orgs/groups |
| audit row per action | `tests/unit/` + `tests/integration/` — connect/disconnect/revoke each write exactly one `audit_event` with actor HMAC, connector id, outcome; I-1 canary: token material and tool arguments never appear in logs (Pulse pipeline) |
| I-3 | contract test: no response body ever contains token fields; SPA code review + axe run on touched routes |

## 5. Files to touch (once unblocked)

1. `contracts/openapi/chat.yaml` — add `:reauth`, `:refresh`, `:revoke` (additive) → regenerate clients (never hand-write).
2. `web/chat/src/mocks/handlers/connectors.ts` + `data/connectors.ts` — mirror the new actions.
3. `backend/src/utinix/vault/` — `integration` schema migration (connector, connection, tool policy, token epoch; `RST` envelope-encrypted token columns; RLS by org) + repository + fake (Vault owner writes/reviews the migration; Conduit supplies the required shape).
4. `backend/src/utinix/relay/` — `ports.py` + `fakes.py` + connector adapters (MCP client, OAuth refresh), outbound HTTP only here.
5. `backend/src/utinix/conduit/` — tool-call admission surface: policy check (`always`/`ask`/`blocked`), connection-state/epoch check before dispatch (ports + internal; no httpx).
6. `backend/src/utinix/api/` — connector router wiring the above (weave-owned; coordinate).
7. Tests per section 4.

## 6. Blockers / open decisions (why this is not coded yet)

| # | Blocker | Who decides |
|---|---|---|
| B1 | **Phase mismatch**: #170 is labeled `phase/P2`; AGENTS.md says "Build only features in the current phase" (P0 now). | leads |
| B2 | **No feature ID** in the issue (repo rule: one issue = one feature ID = one spec). | leads |
| B3 | **ADR 0025 not Accepted** (this draft; token storage + KMS decision). | reviewers in ADR header |
| B4 | **Contract mismatch** (reauth/refresh/revoke vs reconnect): contract PR must land first. | Conduit + Weave + leads |
| B5 | **`integration` schema not built** (P1, Vault) — storage dependency. | Indra |
| B6 | **I-8 ActionRequest substrate missing** — criterion unmettable today; either defer with a recorded decision or wait for the substrate. | leads + Kartick |
| B7 | **Endpoint ownership**: api layer is weave-owned (CODEOWNERS) while the issue tags conduit+relay; Conduit's role is the tool-call gate, not the HTTP surface. | Madhan + leads |

## 7. Build order (after B1–B7 resolve)

1. Contract PR (B4) + regenerate + fake update.
2. Vault migration + repository + fake for `integration` (B5), per ADR 0025 (envelope encryption, RST classes, epoch column).
3. Relay ports/fakes/adapters (OAuth refresh, MCP client) behind the httpx wall.
4. Conduit tool-call admission (policy + epoch checks) with fakes and unit tests.
5. api router wiring (with Weave) + contract/integration/leak tests.
6. Audit rows + I-1 canary; axe pass on touched SPA routes; runbook entry.

Each step is its own small PR (≤400 lines), Conventional Commit title with the right scope
(`contracts`, `vault`, `relay`, `conduit`, ...), `make ci` green locally before push.