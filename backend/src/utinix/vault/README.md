# Vault (`backend/src/utinix/vault`)

Owner: **Indra** · Team: `@SujanixPvtLtd/vault` · Also owns `backend/migrations/`; co-owns `tests/leak/`

The only module that writes SQL. Vault owns the schema, the repositories and **the one retrieval
function**: the only door to document chunks. Vault is the **reference layer**: it is hand-built first,
and every other layer copies its patterns (ports, fakes, typed repositories, tests).

## Where you work

Vault is in the **foundation** layer: it may not import Keystone, Shield or any domain layer, so its
ports take Vault-owned types (`RetrievalScope`) rather than other layers' types.


- `vault/` public surface and `ports.py`/`fakes.py`; `vault/internal/` engine and SQL; `backend/migrations/`.
- When you add SQLAlchemy/psycopg, add the "only vault imports the driver" wall to `pyproject.toml` in the same PR.

## Ports you offer

Factories live in `vault.api`; fakes with the same rules live in `vault.fakes`. Schema: `SCHEMA.md`.

| Port (`vault.ports`) | Factory | Runs as | Used by |
|---|---|---|---|
| `RetrievalPort.retrieve(scope, text, dense, as_of, k)`; `RetrievalScope(org_id, groups)` from the verified session (I-2) | `create_retrieval` | `utinix_api` (EXECUTE only) | Weave |
| `ChunkRepository.publish_version(org_id, document_id, chunks, effective_from)` | `create_chunk_repository` | `utinix_worker` | Lens, Relay |
| `ChunkRepository.replace_chunks(org_id, version_id, chunks, sha256=, complete=JobCompletion(...))`: the same text cut better; the version keeps its id and period, its old chunks stay as `superseded` | `create_chunk_repository` | `utinix_worker` | Lens |
| `KnowledgeIntake.version_with_content(collection_id, family, sha256)`, `.stored_chunks(version_id)`: what a re-upload is compared with, never an answer's source | `create_knowledge_intake` | `utinix_worker` | Lens |
| `HeldVersions.hold_version(org_id, document_id, chunks, effective_from, hold=JobHold(...))`: the same write as a draft that search and dedup never see (ADR 0032) | `create_held_versions` | `utinix_worker` | Lens |
| `HeldReview.held`, `.get`, `.accept`, `.reject` with `Caller(org_id, user_id, roles)` from the verified session (I-2); the role is checked in SQL (I-5) | `create_held_review` | `utinix_api` | API (admin routes) |
| `CollectionAdmin.collections`, `.collection`, `.create`, `.groups` with `Caller` (I-2): collections, their documents and job states, and the groups an audience can name; row-level security decides who reads and creates (I-5), and a create leaves an `audit.collection_created` outbox row of ids only | `create_collection_admin` | `utinix_api` | API (admin routes) |
| `KnowledgeReader.collections`, `.collection`, `.documents` with `Caller` (I-2): the active collections whose audience overlaps the caller's groups, and their documents in force now; row-level security decides (I-5), roles give no extra reach, no groups means nothing | `create_knowledge_reader` | `utinix_api` | API (chat Knowledge reads) |
| `KnowledgeSuggestions.suggest`, `.visible`, `.decide` with `Caller` (I-2): files sent in for a collection and an owner's decision (ADR 0042); SQL decides who sends, sees and approves, never the sender (I-5) | `create_knowledge_suggestions` | `utinix_api` | API (chat Knowledge) |
| `ChatRepository`, `MessageRepository`: text only as `MaskedText` (I-6); `Requester(org_id, user_id)` | `create_chat_repository`, `create_message_repository` (PRs #57, #58) | `utinix_api` | Weave |
| `GatewayRequestRepository.write(record)`: Conduit's `GatewayRequestSink` | `create_gateway_request_repository` | `utinix_api` | Conduit |
| `PolicyChanges.propose`, `.waiting`, `.approve`, `.reject` with `Caller` (I-2), `.history`, `.current(org_id, key)`: four-eyes changes to a policy value (I-9). Shield's custom patterns are the key `shield.custom_patterns` (#779) | `create_policy_changes` | `utinix_api` | Weave approvals, Shield |
| `PolicyValueReader.read(key, scope)`: current `governance.policy_value`, read only (I-9) | `create_policy_value_reader` | `utinix_api` (SELECT only) | Policy |
| `AuditRepository.record(event)`, `.record_tool_call(call)`: separate `utinix_audit` database, INSERT only | `create_audit_repository` | `utinix_audit_writer` | API, workers, agents |
| `AuditOutbox.deliver_one(audit)`, `.state()`: admin decisions from `ops.outbox` into `utinix_audit` | `create_audit_outbox` | `utinix_worker` | `utinix-audit-relay` |

Not built yet: `BlobStore` over SeaweedFS (ADR 0014; the `storage.stored_object` table exists), the
partition and retention job, and source provenance for citations.

## P0 scope

- Postgres 17 + pgvector 0.8.7 + pg_textsearch (BM25); Alembic, one head, expand/contract
- Schema: every P0 table in `SCHEMA.md` (ops, identity, storage, knowledge, retrieval,
  conversation, governance, gateway, assistant; `utinix_audit` with its own Alembic environment)
- **KN-17** Permission-filtered retrieval (L): one SQL function applying `org_id = :org AND audience && :groups AND
  status = 'effective' AND valid @> :as_of` (on the chunk row) to **both** BM25 and dense legs before RRF fusion
- API DB role has `EXECUTE` on the function and no `SELECT` on chunk tables; RLS backstop on `app.user_groups`
- Fail closed: unknown group matches nothing; any error returns `[]`; no semantic cache
- Leak-test harness with Kartick

## P0 build order (WS1 + WS2)

| Day | Build |
|---|---|
| 3 | Schema + Alembic; MaskedText-only message repository |
| 4 | Retrieval SQL function (EXECUTE-only role, RLS backstop); leak harness |
| 4–5 | Hybrid search + RRF in SQL; as-of handling; supersession exclusion |
| 6–8 | Integration tests on Testcontainers; audit INSERT-only role |

## Invariants you own

I-5 (permissions in the query), I-6 at rest (no column stores unmasked user text), every column has a
privacy class (`PUB ORG PER CPI RST AUD`) in its comment.

## Done for P0

Leak suite 0 of 120 probes; fused recall@150 measured; supersession traps return only the current clause.
Later, with k3s (CNPG backups, ADR 0003): a restore from backup passes the same leak suite.

## First tasks

1. ADR 0006: the retrieval function and fail-closed rules (reviewers: Kartick, Rajesh, Madhan).
2. First migration PR: Chunk, DocumentVersion, Clause with the exclusion constraint.
3. Testcontainers fixture (pgvector image) that every integration test uses.

Status (15 Dec 2026): all three are up for review in #18, with ADRs 0013 (databases, schemas,
roles), 0014 (object storage) and 0015 (fleet console) proposed there, and the retrieval port
with its fake. Postgres runs under CNPG once k3s is in place (later; ADR 0003).
