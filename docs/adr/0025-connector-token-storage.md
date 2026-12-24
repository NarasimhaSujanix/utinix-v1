# 0025. Connector token storage and revocation

- Status: Proposed
- Date: 2026-12-17
- Owner: Conduit (Dasharatha)
- Reviewers: Relay (Joel, Ajith), Vault (Indra), leads, Shield + Proof (Kartick)

## Context

Issue #170 (`feat(conduit): accept converse connectors endpoints`, phase/P2) adds connector endpoints
for the chat SPA: list/get, create a custom MCP connector, per-tool policy, and the lifecycle actions
(connect, disconnect, revoke, and the re-auth/refresh variants the issue lists). Its acceptance
criteria require tokens stored encrypted at rest, immediate invalidation on revoke, and an audit row
per lifecycle action. The invariants in scope are I-1 (credential values never in logs), I-3 (OAuth
tokens never in `localStorage`; BFF cookie only) and I-8 (connect/disconnect/revoke as an approved
ActionRequest where shared data is affected). The issue itself states this ADR is needed before coding.

Forces at play:

- **An encryption pattern already exists.** ADR 0013 rule 4: `RST` columns are encrypted at the
  application layer with a per-org data key (envelope encryption). DB credentials are CNPG-managed
  secrets. No external KMS exists in the P0/P2 deployment (single org, Spark A, local processes per
  ADR 0003).
- **A home for connectors already exists on paper.** `backend/src/utinix/vault/SCHEMA.md` plans an
  `integration` schema (P1: `connector`, `connection`, `sync_cursor` tables). It is not built yet.
- **The outbound-HTTP wall is fixed.** Only `cortex` and `relay` may import `httpx`
  (import-linter contract), and `relay/__init__.py` names Relay "the only module with connector
  SDKs". Connector tool calls must therefore leave the box through Relay, not Conduit.
- **The HTTP surface is contracts-first and weave-owned.** `contracts/openapi/chat.yaml` already
  defines `/api/v1/connectors*` (list, get, create, `:connect`, `:disconnect`, `:reconnect`,
  per-tool policy patch). CODEOWNERS puts `/backend/src/utinix/api/` under the weave team. Note the
  mismatch: #170 lists `:reauth`, `:refresh` and `:revoke`; the contract and the SPA fake handler
  (`web/chat/src/mocks/handlers/connectors.ts`) have `:reconnect` instead. Adding endpoints is a
  non-breaking contract change, but contracts still come first.
- **I-8 has no substrate yet.** There is no ActionRequest table or flow in the backend; the
  acceptance criterion "connect/disconnect/revoke as ActionRequest where it affects shared data"
  cannot be fully met until that exists (or until those actions are judged non-shared, which needs a
  lead decision).

## Decision

1. **Server-side only, one home.** Connector OAuth tokens are stored only in the database, in the
   Vault `integration` schema's `connection` table (P1 schema per SCHEMA.md, built by Vault with
   this ADR's rules). No token material in Conduit config, environment variables, logs, traces,
   metrics, browser storage, or cookies other than the BFF session cookie.
2. **Envelope encryption, per org.** Token ciphertext columns carry privacy class `RST` and are
   encrypted at the application layer with a per-org data key (DEK), the DEK wrapped by a per-org
   key-encryption key (KEK) — the ADR 0013 rule 4 pattern, reused unchanged. In this phase the KEK
   is a CNPG-managed secret on Spark A; no external KMS is introduced.
3. **Revoke is immediate and fail-closed.** Revoking deletes (or zeroes) the ciphertext and bumps a
   per-connection token epoch. Any in-flight or cached use of the old epoch fails closed; there is
   no long-lived token cache anywhere in the path. Tool-call admission re-reads the connection state
   per call.
4. **Audit reuses the existing chain.** One `audit.audit_event` row per connect/disconnect/revoke
   (actor HMAC, connector id, outcome, request id; never token material, never message content),
   written through Vault's `AuditRepository` like Weave's `VaultAuditSink` pattern.
5. **Conduit enforces, Relay executes.** The api layer exposes the endpoints (weave-owned, contract
   first). Tool-policy (`always`/`ask`/`blocked`) is enforced at the gateway/admission boundary —
   Conduit's `GatewayPort` sees the tool call and the policy decision, and Relay performs the
   outbound HTTP to the connector or MCP server. No layer imports another's internals; the httpx
   wall stays.
6. **Contract first for the action mismatch.** The `:reauth`/`:refresh`/`:revoke` actions from #170
   are added to `contracts/openapi/chat.yaml` (plus regenerated clients and updated SPA fake
   handlers) in a contract PR before any backend implementation. `:reconnect` stays; the new
   actions are additive.

## Alternatives considered

| Option | Why not |
|---|---|
| Tokens in env vars or Conduit config | Multi-connector, multi-user, needs rotation and revocation; env is process-wide, leaks into crash dumps and logs, cannot be revoked per user. |
| External KMS/HSM now (HashiCorp Vault, cloud KMS) | P0/P2 is one org on Spark A with local processes (ADR 0003); adds ops burden and licence questions (ADR 0002). Envelope encryption with a CNPG-held KEK gives the same at-rest guarantee; the switch trigger below governs the upgrade. |
| Plaintext columns with only DB/disk encryption | A database dump, backup, or replica leak exposes live tokens. Application-layer envelope encryption matches the existing RST rule (ADR 0013). |
| Tokens readable by the SPA (localStorage or JS-readable cookie) | Violates I-3 outright; the BFF cookie carries the session, never connector credentials. |
| Conduit performs the outbound connector HTTP | Breaks the httpx-only-cortex-relay wall and Conduit's role as an in-process admission gateway (ADR 0012). Relay owns connector SDKs. |
| Endpoints inside the conduit package | HTTP lives in the api layer (weave-owned per CODEOWNERS); Conduit stays a domain layer with `api.py`/`ports.py`. |

## Switch trigger

Move the KEK to an external KMS/HSM when any of: the platform goes multi-org or sovereign-cloud
(phase/P5), a security review or customer audit mandates hardware-backed keys, or KEK rotation
becomes a compliance requirement stronger than CNPG secret rotation. Revisit the no-cache rule if
token re-reads per tool call ever miss a latency budget agreed with Weave (measure first).

## Consequences

Easier: one encryption pattern and one audit path are reused, so reviewers compare against ADR 0013
and Weave's sink; revocation has a single, testable semantic (epoch bump + ciphertext delete).
Harder: #170 depends on the `integration` schema (Vault, P1) being built first, on a contract PR for
the new actions, and on a lead decision for the I-8 ActionRequest criterion (or its deferral).
Must verify: revoke invalidates in-flight streams (integration test with a cancelled generation),
no token material reaches Pulse logs (I-1 canary test like Conduit's), and RLS keeps connections
org-scoped.