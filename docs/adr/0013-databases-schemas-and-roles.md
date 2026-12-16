# 0013. Databases, schemas and roles

- Status: Proposed
- Date: 2026-12-15
- Owner: Vault (Indra)
- Reviewers: Keystone (Rajesh), Pulse (Lourdu Raju), Bedrock (Lourdu Raju), Shield + Proof (Kartick), leads

## Context

Plan 03 section 6 defines about 40 entities across tenancy, conversation, knowledge, assistants,
agents, governance, channels and memory, with a privacy class per column (`PUB ORG PER CPI RST
AUD`). They have very different lifetimes and readers:

- Audit rows are append-only, kept at least 180 days in India (CERT-In, I-11), read by auditors,
  and must survive a bad application migration.
- Chunks must be unreadable by the API role except through one function (ADR 0006).
- DBOS (agents, P3) wants its own system database.
- Keycloak owns its own schema and upgrades it on its own schedule.
- Messages and chats grow fastest and need monthly retention jobs.

One database with everything in `public` makes grants coarse, makes a migration mistake reach the
audit trail, and makes backups all-or-nothing.

## Decision

### Databases (per customer deployment, one CloudNativePG cluster)

| Database | Owner | Why separate |
|---|---|---|
| `utinix` | Vault | The application: everything users and admins create |
| `utinix_audit` | Pulse (written through Vault) | INSERT-only, hash-chained, own retention and own backup schedule; an app migration cannot touch it |
| `utinix_dbos` | Weave (agents) | DBOS system database (P3); workflow state is not business data |
| `keycloak` | Keystone | Upstream-managed schema |

P3 (HA) moves `utinix_audit` to its own CNPG cluster so an app-database failover never pauses
audit writes. Langfuse runs off the serving box on Spark B with its own storage (ADR 0010) and
is not part of a customer deployment. The Sujanix fleet console has its own database at Sujanix,
never on a customer cluster (ADR 0015).

### Schemas inside `utinix`

| Schema | Entities (plan 03 section 6) | Main writer |
|---|---|---|
| `identity` | org, department, app_user, user_group, group_member, role_assignment, access_template | Keystone (SCIM/LDAP sync) |
| `conversation` | chat, message, block, citation, source_ref, feedback, chat_share, project, project_file, memory_item | Weave |
| `knowledge` | collection, document, document_version, clause, chunk, ingestion_job | Lens, Relay (worker role) |
| `retrieval` | `search_chunks()` and helpers only; no tables | Vault |
| `assistant` | assistant, assistant_version, assistant_share, prompt_template | Weave |
| `agent` | agent, agent_version, tool_binding, action_request, approval, schedule | Weave (agents) |
| `governance` | change_request, policy_value, access_request, access_review, legal_hold, incident, purpose_register, risk_assessment, consent_notice, control | Policy, Keystone, Shield |
| `integration` | connector, connection, sync_cursor, channel, webhook | Relay |
| `gateway` | model_route, budget, app_key (hashed), gateway_request (metadata only) | Conduit |
| `storage` | stored_object (metadata for every blob in object storage, ADR 0014) | Vault |
| `ops` | feature_flag, job_lease, outbox | Vault |

### Schemas inside `utinix_audit`

| Schema | Tables |
|---|---|
| `audit` | audit_event (partitioned by month), tool_call_audit, chain_head (signed heads) |
| `evidence` | retention_run, time_sync_check, export_manifest |

### Rules every table follows

1. `org_id uuid NOT NULL` on every row, `FORCE ROW LEVEL SECURITY`, policy on
   `current_setting('app.org_id')`. On-prem has one org today; P5 sovereign cloud hosts several.
2. Primary keys are UUIDv7 (time-ordered, no sequence leak across tenants).
3. Every column carries its privacy class as the first token of its comment; a test fails the
   migration if any column in a managed schema lacks one.
4. Personal text is stored only as masked text (I-6). `RST` columns (HR, vigilance) are also
   encrypted at the application layer with a per-org data key (envelope encryption).
5. Large or growing tables (`conversation.message`, `audit.audit_event`,
   `gateway.gateway_request`) are range-partitioned by month so retention is `DROP PARTITION`,
   not a slow `DELETE`.
6. Cross-database references are plain UUIDs, never foreign keys.
7. Migrations: Alembic, one head per database, expand/contract only, written or reviewed by Vault.

### Roles (no human logs in with these)

| Role | Database | Grants |
|---|---|---|
| `utinix_migrator` | all app DBs | Owns schemas and tables; used only by the migration job |
| `utinix_api` | `utinix` | DML on its schemas, `EXECUTE` on `retrieval.*`, **no** `SELECT` on `knowledge` |
| `utinix_worker` | `utinix` | DML on `knowledge`, `integration`, `storage`, `ops`; no `retrieval` |
| `utinix_retrieval_owner` | `utinix` | `NOLOGIN`; owns `search_chunks()`; `SELECT` on `knowledge` |
| `utinix_audit_writer` | `utinix_audit` | `INSERT` only on `audit.*`; no `UPDATE`, `DELETE`, `TRUNCATE` |
| `utinix_auditor` | `utinix_audit` | `SELECT` only; used by the admin console's audit pages |
| `utinix_monitor` | all | `pg_monitor`; metrics only, no table data (Pulse exporter) |

Credentials are CNPG-managed secrets, rotated by CNPG; the app never sees the superuser.

## Alternatives considered

| Option | Why not |
|---|---|
| One database, `public` schema | Coarse grants; app migration can reach audit; one backup policy for all data |
| Database per layer (12 DBs) | Breaks transactions that span ACL, version and audit write-ahead; more connections on one GB10 |
| Separate Postgres per customer org inside one cluster (P5) | Decide at P5; RLS on `org_id` keeps both options open |
| MongoDB / document store for chats | Second engine to run air-gapped; no RLS; no joins to ACL |

## Switch trigger

- `utinix_audit` write latency p95 above 20 ms or any audit write lost during an app failover:
  move it to its own cluster (planned for P3 regardless).
- More than 5 orgs on one sovereign-cloud cluster, or one org's data residency differs:
  database per org.

## Consequences

- Easier: grants can be read and tested; audit survives app mistakes; retention is cheap.
- Harder: two Alembic environments (`utinix`, `utinix_audit`); the audit write is a second
  connection, so the request writes audit **after** commit through an outbox in `ops` to avoid a
  lost row on crash.
- Must verify: a grants test per role on Testcontainers; the privacy-class comment test; RLS
  tests with two orgs; restore drills for each database separately.

```
                        one CNPG cluster per customer (P0-P2)
   +-----------------------------------------------------------------------+
   |  utinix (app)                         utinix_audit        keycloak     |
   |  identity  conversation  knowledge    audit  evidence     (upstream)  |
   |  assistant agent governance           INSERT-only                      |
   |  integration gateway storage ops      hash-chained       utinix_dbos  |
   |  retrieval: search_chunks() only door                     (P3 agents)  |
   +-----------------------------------------------------------------------+
            |                         |
     WAL + base backups        WORM export (Object Lock)
            v                         v
     SeaweedFS bucket          SeaweedFS bucket            (ADR 0014)
```
