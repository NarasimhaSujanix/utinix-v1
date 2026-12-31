# Vault schema design (all phases)

Owner: Vault (Indra). Source: plan 03 §4.6–4.7 and §7, ADR 0006, 0013, 0014. Reference: the
Verity-AI vault (12 migrations) for the job queue, request context, four-eyes and RLS patterns.

This is the map. Tables marked **P0** are built now; the rest are built when their phase starts
(AGENTS.md: current phase only). Each table's owning layer reviews its columns.

## Rules for every table

1. `id uuid` from `ops.uuid7()` (time-ordered); `org_id uuid NOT NULL`; `FORCE ROW LEVEL SECURITY`.
2. The first token of every column comment is its privacy class: `PUB ORG PER CPI RST AUD`.
   `tests/integration/test_knowledge_schema.py` fails on any column without one.
3. Personal text is stored only masked (I-6). Repositories take `MaskedText`, never `str`.
4. No raw user ids in logs or audit: audit uses an HMAC of the user id (`actor_hmac`).
5. Fast-growing tables are range-partitioned by month (`message`, `gateway_request`,
   `audit_event`), with a `DEFAULT` partition so an insert never fails for a missing month.
6. Cross-database references are plain UUIDs, never foreign keys. Within the database, foreign
   keys carry `org_id` (`(org_id, x_id)` → `UNIQUE (org_id, id)`), so no row points into another org.
7. Expand/contract only: a merged migration is never edited.

## Request context (set by Vault, per transaction, from Keystone's verified session)

`ops.set_request_context(org, user, groups, roles)` sets `app.org_id`, `app.user_id`,
`app.user_groups` (comma-joined) and `app.user_roles` with `is_local = true`, so they clear at
commit. Nothing set means no org, no user, no groups: every policy returns zero rows (fail closed).
Helpers: `ops.current_org()`, `ops.current_user_id()`, `ops.current_groups()`,
`ops.has_role(text)`.

## Roles

| Role | Login | What it may do |
|---|---|---|
| `utinix_migrator` | migration job | owns everything |
| `utinix_api` | API process | DML on `identity` (writes need `directory_sync` or an admin role in the request context), `conversation`, `assistant`, `governance`, `gateway`; `INSERT` on `ops.outbox`; `EXECUTE` on `retrieval.*`; **no** `SELECT` on `chunk` or `clause` |
| `utinix_worker` | Lens, Relay workers | DML on `knowledge`, `storage`; the ingestion queue functions; outbox relay (`UPDATE` of delivery columns only); no chat tables |
| `utinix_retrieval_owner` | no | owns `retrieval.search_chunks()`; reads `knowledge.chunk` |
| `utinix_storage_guard` | no | owns `storage.bytes_releasable()`; reads key and hold columns of every org's `stored_object` |
| `utinix_held_reviewer` | no | owns `knowledge.accept_held_ingestion()` and `reject_held_ingestion()`; within the caller's org it may change only the status, period and approval columns of a draft version, its clauses and chunks, the decision columns of the job, and add an outbox row (0021, ADR 0032) |
| `utinix_suggestion_desk` | no | owns `knowledge.suggest_document()`, `decide_suggestion()` and `waiting_suggestions()` (only `utinix_api` may run them); within the caller's org it may add a suggestion, change its decision columns, insert the approved file's `ingestion_job` and add an outbox row (0037, ADR 0042) |
| `utinix_monitor_guard` | no | owns the Monitoring functions `conversation.usage_totals()`, `usage_by()`, `feedback_totals()`, `feedback_reviews()` and `close_feedback()` (only `utinix_api` may run them; each checks the caller's role and org itself); in every org it reads only `id`, `org_id`, `chat_id`, `user_id`, `role`, `created_at` of `message` (never `text`), `id`, `org_id`, `assistant_id` of `chat`, all of `feedback`, `id`, `org_id`, `display_name`, `department_id`, `status` of `app_user`, `id`, `org_id`, `name` of `department`, and `id`, `org_id`, `name`, `owner_user_id` of `assistant`; may update only `feedback.closed_at`, `closed_by` (0035, AD-MO-01) |
| `utinix_audit_writer` | API, worker | `INSERT` only on `utinix_audit.audit.*` |
| `utinix_auditor` | console audit pages | `SELECT` only on `utinix_audit` |

Admin roles (AD-US-17, seeded; values of `identity.role_assignment.role`):
`platform_admin`, `security_admin`, `assistant_owner`, `knowledge_owner`, `budget_owner`,
`auditor`, `member`. A platform admin grants any role; a security admin all but the two admin
roles; nobody grants to themselves. Context-only roles (never assigned): `directory_sync`
(Keystone's login and directory sync) and `scanner` (the upload scan job).

## Database `utinix`

### `ops` (P0): helpers, flags, leases, outbox

| Table | Key columns | Notes |
|---|---|---|
| `feature_flag` | `key`, `enabled`, `owner`, `expires_at` | DoD 9: every flag has an owner and an expiry |
| `job_lease` | `name`, `holder`, `expires_at` | one runner per periodic job (retention, reaper) |
| `outbox` | `topic`, `payload jsonb`, `available_at`, `sent_at`, `attempts` | audit rows leave in the same transaction as the change, then a relay copies them to `utinix_audit` (ADR 0013) |
| `data_key` | `org_id`, `version`, `kek_id`, `wrapped_key` | per-org data key for `RST` columns, wrapped by the KEK (a deployment secret, `UTINIX_VAULT_KEK`); immutable, rotation adds a version (ADR 0013 rule 4, #178) |

### `identity` (P0): Keystone writes, everyone reads their org

| Table | Key columns | Notes |
|---|---|---|
| `org` | `name`, `slug`, `release_gate_pct`, `second_approver_threshold` | plan 03 §4.6; no API write: settings change only by applying an approved ChangeRequest (I-9) |
| `department` | `code`, `name` | |
| `app_user` | `idp_subject`, `display_name` PER, `email` PER, `department_id`, `status` | unique `(org_id, idp_subject)`; never keyed by email |
| `user_group` | `name`, `source` (`idp`/`local`), `external_id` | AD-US-28: IdP group claim → group; `external_id` is the full path (`/north/billing`) and is what a claim matches (0031, #83) |
| `group_member` | `group_id`, `user_id`, `source` | |
| `role_assignment` | `user_id`, `role`, `granted_by`, `expires_at` | role from the seeded list |
| `access_template` | P1 (AD-US JML) | |

### `knowledge` (P0): Lens and Relay write as `utinix_worker`; read only via `retrieval`

Built in 0001–0002: `collection`, `document`, `document_version`, `clause`, `chunk`. Added now:

| Table / column | Notes |
|---|---|
| `collection` + `description`, `status`, `owner_user_id`, `default_audience text[]` | AD-KN-01/02/10 wizard and access step |
| `collection` + `department_id` (FK with `org_id` to `identity.department`), `include_extensions text[]`, `exclude_patterns text[]`, `max_file_bytes`, `skip_duplicates`, `personal_data` (`mask`, `hold`), `reading_profile` (`knowledge`), `effective_from_rule` (`document`, `upload`, `per_file`) (0034) | AD-KN-02 wizard steps; the API enforces them at `POST /admin/v1/ingestions` before a job exists. Defaults keep a collection made before 0034 as it was |
| `collection_source` | `kind` (`upload`, `smb`; P1 `sharepoint`, `web`), `config jsonb` without secrets, `enabled` |
| `document` + `source_id`, `external_ref` | where the file came from |
| `document_version` + `sha256`, `byte_size`, `mime_type`, `page_count`, `uploaded_by`, `approved_by`, `approved_at` | four-eyes: uploader never approves (Verity V0012) |
| `chunk.content_tsv` = `to_tsvector('simple', knowledge.lexical_text(content))` (0026): sentence marks of every scheduled language split words in any locale | lexical leg finds each word (ADR 0006, 0034) |
| `chunk` + `page_start`, `page_end` (1-based, NULL without pages), `breadcrumb text[]` (masked heading path, at most 16 segments and 500 characters; replaces `section_path`), `bboxes jsonb` | citations show the page; source drawer (MR-14) highlights the quote |
| `ingestion_job` | `status`, `attempts`, `run_after`, `locked_by`, `locked_at`, `error_code` | AD-KN-13 first-read pipeline; claim with `FOR UPDATE SKIP LOCKED`, heartbeat, backoff, stale-lock reaper (Verity V0005) |
| `ingestion_job` + `findings jsonb`, `decision`, `decided_by`, `decided_at`; `status` also `held`, `rejected` (0022) | a held document (ADR 0032): `findings` is 1 to 500 doubtful tables as page, box and counts, numbers and one boolean only (`valid_held_findings()` refuses any string, so no document text fits, I-1); the decision columns are filled by accept or reject, from the session's user (I-2) |

Readers by audience (0033). Besides the admin and auditor roles (0006), `utinix_api` reads an
active `collection` whose `default_audience` overlaps the session's groups, that collection's
`document` rows and their `effective` `document_version` rows, never drafts, chunks or clauses.
It backs the chat app's Knowledge section (`KnowledgeReader`); the groups come only from the
verified session (I-2), and no groups means no rows (I-5).

Files sent in for a collection (0037, ADR 0042). `suggestion` holds a file someone sent for a
collection they can read: its masked name and reason, who sent it, and the decision. Only two
functions write it, both owned by `utinix_suggestion_desk` (no login):

- `suggest_document()`: the collection must be readable to the session's groups; at most 20
  waiting for each person. The same file sent twice is one row.
- `decide_suggestion()`: a `knowledge_owner` who can read the collection and is not the sender.
  Approving inserts the `ingestion_job` in the same transaction; until then there is none, so
  Lens never sees the file.

`utinix_api` reads its own rows and, as a knowledge owner, every waiting one it may decide on.

Held documents (0022, ADR 0032). Lens holds a document whose table numbers two OCR readers did
not agree on instead of refusing it:

- **Hold** (`utinix_worker`): `hold_ingestion_job()` is the worker's third exit beside
  `complete_` and `quarantine_ingestion_job()`, under the same claim check. In one transaction
  the version, its clauses and its chunks are written with status `draft`, and the job becomes
  `held` with its findings. A draft is invisible: `retrieval.search_chunks()` and the content
  dedup lookup both ask for `effective`. A worker that lost its claim writes nothing.
- **Accept** (`utinix_api`, role `knowledge_owner`): `accept_held_ingestion()` makes the draft
  the version in force exactly as written and closes the current version at that instant, as a
  publish does; the job becomes `done`. It starts on the requested `effective_from`, or at the
  acceptance when none was requested. Refused, changing nothing: `not_held`; `version_superseded`
  (a version written after the hold is or was in force, or the version in force starts no
  earlier than this one would); `window_ended` (its own period is over); `self_approval`
  (`document_version.uploaded_by` is the caller: four-eyes, Verity V0012).
- **Reject** (same caller): `reject_held_ingestion()` deletes the draft's chunks and clauses,
  leaves the version as a `withdrawn` tombstone and sets the job `rejected`: terminal, and not
  in the quarantine list.
- Both are `SECURITY DEFINER`, owned by `utinix_held_reviewer`: the API keeps no write grant on
  versions or chunks. The organisation and the role are checked in SQL from the request context
  (I-5), and each decision adds an `ops.outbox` row (`audit.ingestion_accepted` or
  `audit.ingestion_rejected`: ids and counts only) in the same transaction.

Held for personal data (0034, AD-KN-02). In a collection whose `personal_data` is `hold`, a
document in which Shield masked anything is held the same way, with NULL `findings`,
`error_code` `personal_data` and `failure_detail` `personal_data_review`; the held-draft check
allows NULL findings for exactly that pair. Accept and reject are unchanged. It is still masked
(I-6): the hold is a review, not an unmask.

**Read Quality** (KN-06, migration 0036): `read_report` has one row for each ingestion job: counts,
page numbers and problem codes, never text. Owners, admins and auditors read it. `accept_reading()`
and `reread_document()` are owned by `utinix_held_reviewer` and add an `ops.outbox` row;
`ingestion_job.replaces_version` marks a re-read, which replaces the passages of that version.
`published_readings(collection)` (migration 0039), also owned by `utinix_held_reviewer`, gives the
counts of each version in force to anyone in the collection's audience, for the chat app: no page
numbers, no codes, and no grant on `read_report` for readers.

### `retrieval` (P0): functions only

`search_chunks()` (ADR 0006). No tables, ever.

### `storage` (P0): metadata for every object in SeaweedFS (ADR 0014)

| Table | Key columns | Notes |
|---|---|---|
| `stored_object` | as ADR 0014: `bucket`, `object_key`, `sha256`, `size_bytes`, `sniffed_mime`, `scan_status` (`pending`, `clean`, `blocked`), `privacy_class`, `owner_kind` + `owner_id`, `retention_until`, `legal_hold`, `display_name` PER, `created_by`, `scanned_at`, `deleted_at` | keys are content-addressed, so one key can back rows in several orgs: bytes are deleted only when `storage.bytes_releasable()` says no row uses or holds them; only the `scanner` records a verdict |

### `conversation` (P0): Weave writes; each user sees only their own

| Table | Key columns | Notes |
|---|---|---|
| `chat` | `user_id`, `assistant_id`, `title` PER masked, `pinned`, `deleted_at` | |
| `message` | `chat_id`, `user_id`, `role`, `text` PER/CPI masked, `status`, `refusal_reason`, `model`, `latency_ms`, `request_id`, `question_flagged` | monthly partitions; PK `(id, created_at)`; append-only, so Shield's flag on a question sits on its reply (#534) |
| `citation` | `message_id`, `chunk_id`, `document_version_id`, `clause_id`, `quote` ORG, `ordinal` | CH-32: the verified quote |
| `feedback` | `message_id`, `user_id`, `rating`, `reason`, `comment` PER masked, `closed_at`, `closed_by` | CH-25/26; admins read it only through `conversation.feedback_reviews()`, usage only as counts through `usage_totals()` and `usage_by()` (AD-MO-01) |
| `user_preference` | `user_id`, `key`, `value jsonb` | SH-37 |
| `artifact` | `user_id`, `chat_id`, `message_id`, `type` (Document, Code), `title` PER masked, `current_version`, `deleted_at` | ADR 0029; owner-only RLS |
| `artifact_version` | `artifact_id`, `version`, `body` PER masked (≤ 64 KiB, `size_bytes` checked against it), `citations jsonb`, `created_by` | ADR 0029 as amended on #169: bodies in Postgres, append-only |
| `block`, `source_ref`, `chat_share` (hashed token, I-10), `project`, `project_file`, `memory_item` | P1 | |

### `assistant` (P0): assistants and Proof records

| Table | Key columns | Notes |
|---|---|---|
| `assistant` | `slug`, `name`, `owner_user_id`, `status` | P0 has one, read-only (AD-AS-01) |
| `assistant_version` | `assistant_id`, `version_no`, `config jsonb`, `status` | promotion = released |
| `test_set` | `assistant_id`, `name`, `version`, `status`, `approved_by`, `case_count`, `object_id` | AD-PF-04 |
| `eval_run` | `assistant_version_id`, `test_set_id`, `status`, `scores jsonb`, `started_at`, `finished_at` | AD-PF-06 |
| `release_check` | `assistant_version_id`, `eval_run_id`, `gate_pct`, `result_pct`, `passed`, `change_request_id` | AD-AS-11: promote needs a passing check and a ChangeRequest |

### `governance` (P0 core; registers later)

| Table | Notes |
|---|---|
| `change_request` | plan 03 §4.7: `kind`, `target_ref`, `diff`, `proposer_id`, `reason`, `required`, `proof_run_id`, `status`, `expires_at`, `applied_at` |
| `change_approval` | one row per approver; a trigger rejects the proposer (I-9) |
| `policy_value` | `key`, `scope`, `value jsonb`, `version`, `applied_cr_id`; written only by applying a ChangeRequest. `shield.custom_patterns` holds the whole pattern set (#779): every version stays in its applied `change_request`, whose `diff.base_version` is the version it was edited from |
| `shield_decision` | AD-SF-11 decision log: rule, action, request id; no content |
| `access_request`, `access_review`, `legal_hold`, `incident`, `purpose_register`, `risk_assessment`, `consent_notice`, `control` | P1–P4 (§10 compliance records) |

### `gateway` (P0): Conduit

| Table | Notes |
|---|---|
| `model_register` | AD-MD-01: alias, kind (`reason`, `embed`, `rerank`), served model, digest, status |
| `model_route` | AD-GW-02: one read-only `general` route in P0 |
| `gateway_request` | AD-GW-10: exactly `conduit.ports.GatewayRequestRecord`; monthly partitions; no content. 0030 adds `provider`, `cost_inr`, `litellm_call_id` (ADR 0033, #579) |
| `budget`, `app_key` (hashed) | P1 |

### `integration` (connector, connection, sync_cursor; built for #178)

| Table | Key columns | Notes |
|---|---|---|
| `connector` | `slug`, `display_name`, `kind` (mcp, oauth_api, portal), `enabled` | per org; only a platform admin adds or changes one |
| `connection` | `connector_id`, `owner_user_id` (NULL = shared), `status`, `token_epoch`, `access_token`, `refresh_token` (`RST`, sealed with the org data key) | a check rejects anything but a sealed value; revoke wipes both tokens and must move the epoch forward; one live connection per owner and connector; owner's and admins' eyes only |
| `sync_cursor` | `connection_id`, `resource`, `position`, `synced_at` | delta position per synced container; workers write |

### `agent` (P3), channels (P4)

Not built yet. `StaffChannel` and `ConsumerChannel` stay separate tables (admin DNR-02);
`GatewayRequest` and `AccessRequest` stay separate (admin DNR-01).

## Database `utinix_audit` (P0): its own Alembic environment

| Schema.table | Notes |
|---|---|
| `audit.audit_event` | `at`, `actor_hmac`, `action`, `object_type`, `object_id`, `outcome`, `request_id`, `details jsonb` (no content), `prev_hash`, `hash`; monthly partitions; a trigger chains each row to the previous one per org |
| `audit.tool_call_audit` | CO-10: tool, arguments digest, outcome, latency |
| `audit.chain_head` | last hash per org, for signed heads and verification |
| `evidence.*` | P1: retention runs, time-sync checks, export manifests |

`utinix_audit_writer` has `INSERT` only: no `UPDATE`, `DELETE` or `TRUNCATE`, so a tampered row
breaks the chain and the verifier finds it.

## Build order (one PR each, at most 400 lines)

1. This document.
2. `0003_ops_foundation`: helpers, `ops` tables, request context.
3. `0004_identity`.
4. `0005_storage`.
5. `0006_knowledge_metadata` + `0007_ingestion_queue`.
6. `0008_conversation` + `MaskedText` + chat and message repositories.
7. `0009_assistant_governance`.
8. `0010_gateway` + `GatewayRequestRepository` (Conduit's sink).
9. `utinix_audit` environment + `AuditRepository`.
