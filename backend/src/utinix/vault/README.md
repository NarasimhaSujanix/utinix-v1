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

| Port | Used by |
|---|---|
| `RetrievalPort.retrieve(scope, text, dense, as_of, k) -> list[RetrievedChunk]`; `RetrievalScope(org_id, groups)` is built by Keystone from the verified session (I-2) | Weave |
| `ChatRepository`, `MessageRepository` (accepts `MaskedText`, never `str`; the type lives in `utinix.contracts` so Vault can import it) | Weave |
| `ChunkRepository.upsert_chunks(...)` with audience + validity | Lens, Relay |
| `AuditRepository.append(...)` INSERT-only, into the separate `utinix_audit` database (ADR 0013, proposed in PR #18) | Pulse/audit |
| `BlobStore` (`put_stream`, `get_stream`, `presign_get`, `delete`, `set_legal_hold`) over SeaweedFS S3 (ADR 0014, proposed in PR #18) | Lens, Weave, Relay |

## P0 scope

- Postgres 17 + pgvector 0.8.7 + pg_textsearch (BM25); Alembic, one head, expand/contract
- Schema: Chat, Message (MaskedText), Collection, Document, DocumentVersion, Clause, Chunk with
  `audience text[]`, `valid tstzrange` + exclusion constraint (one current version per clause)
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
