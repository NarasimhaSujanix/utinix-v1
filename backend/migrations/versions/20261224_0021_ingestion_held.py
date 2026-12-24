"""Held ingestions: a draft version an owner accepts or rejects (KN-06, ADR 0027)

Lens reads a scanned table twice, with a vision model and with line OCR, and compares the
digits. Until now a mismatch refused the whole document. Now the document is read to the end,
masked, chunked and embedded, and kept where nobody can search it until a knowledge owner has
looked at the doubtful tables:

- `held`: the job's new state. Its version, clauses and chunks are written with status `draft`,
  which `retrieval.search_chunks()` and the content-dedup lookup never return (both ask for
  `effective`). `hold_ingestion_job` is the worker's exit for such a job, beside
  `complete_ingestion_job` and `quarantine_ingestion_job` and under the same lock check.
- `findings`: where each doubtful table is (page, box) and how many numbers disagreed. Numbers
  and one boolean only; `valid_held_findings` refuses a string anywhere, so no digit or cell of
  the document can travel in it (I-1).
- `accept_held_ingestion`: the draft becomes the version in force exactly as written, with the
  supersede rules of a publish, and the job is `done`. Nothing is read again.
- `reject_held_ingestion`: the draft's chunks and clauses are deleted, the version row stays as
  a `withdrawn` tombstone, and the job is `rejected`: terminal, and not in the quarantine list.

Accept and reject are the API's, for a knowledge owner of the job's organisation, and the
decider is the request context's user (I-2, I-5). They are SECURITY DEFINER, owned by
`utinix_held_reviewer` (NOLOGIN), because the API has no write grant on versions or chunks and
must not gain one (ADR 0006). The owner role holds only the columns these two functions change.
Each decision leaves an `ops.outbox` row in the same transaction (ids and counts only).

Adds only: no existing row changes. The downgrade turns held and rejected jobs back into what
they were before this migration, a quarantined `low_quality` refusal, and removes their drafts.
"""

from __future__ import annotations

from alembic import op

revision: str = "0021_ingestion_held"
down_revision: str | None = "0020_chunk_page_breadcrumb"
branch_labels: str | None = None
depends_on: str | None = None

REVIEWER = "utinix_held_reviewer"  # owns accept/reject; no login, no other rights

UPGRADE = r"""
-- TRUE when p is what Lens may store about held tables: 1 to 500 objects (the bound is
-- utinix.vault.ports.MAX_HELD_FINDINGS) in at most 128 KiB, each with exactly the seven
-- numeric keys. No string is accepted anywhere, so no document text fits.
CREATE FUNCTION knowledge.valid_held_findings(p jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    f jsonb;
    k text;
    e jsonb;
BEGIN
    IF p IS NULL OR jsonb_typeof(p) <> 'array' THEN
        RETURN false;
    END IF;
    IF jsonb_array_length(p) NOT BETWEEN 1 AND 500
       OR length(p::text) > 131072 THEN
        RETURN false;
    END IF;
    FOR f IN SELECT jsonb_array_elements(p) LOOP
        IF jsonb_typeof(f) <> 'object' THEN
            RETURN false;
        END IF;
        IF (SELECT array_agg(key ORDER BY key COLLATE "C") FROM jsonb_object_keys(f) AS key)
           IS DISTINCT FROM ARRAY['bbox', 'extra', 'missing', 'numbers', 'page',
                                  'substitutions', 'unfinished'] THEN
            RETURN false;
        END IF;
        IF jsonb_typeof(f->'page') <> 'number' OR (f->>'page') !~ '^[1-9][0-9]{0,5}$'
           OR jsonb_typeof(f->'unfinished') <> 'boolean'
           OR jsonb_typeof(f->'bbox') <> 'array' THEN
            RETURN false;
        END IF;
        FOREACH k IN ARRAY ARRAY['numbers', 'missing', 'extra', 'substitutions'] LOOP
            IF jsonb_typeof(f->k) <> 'number' OR (f->>k) !~ '^(0|[1-9][0-9]{0,8})$' THEN
                RETURN false;
            END IF;
        END LOOP;
        IF jsonb_array_length(f->'bbox') <> 4 THEN
            RETURN false;
        END IF;
        FOR e IN SELECT jsonb_array_elements(f->'bbox') LOOP
            IF jsonb_typeof(e) <> 'number' THEN
                RETURN false;
            END IF;
            IF (e #>> '{}')::numeric NOT BETWEEN 0 AND 1 THEN
                RETURN false;
            END IF;
        END LOOP;
    END LOOP;
    RETURN true;
END $$;

ALTER TABLE knowledge.ingestion_job DROP CONSTRAINT ingestion_job_status_check;
ALTER TABLE knowledge.ingestion_job
    ADD CONSTRAINT ingestion_job_status_check CHECK (status IN
        ('queued', 'running', 'failed', 'done', 'quarantined', 'held', 'rejected')),
    ADD COLUMN findings jsonb
        CONSTRAINT ingestion_job_findings_shape
            CHECK (findings IS NULL OR knowledge.valid_held_findings(findings)),
    ADD COLUMN decision text
        CONSTRAINT ingestion_job_decision CHECK (decision IN ('accepted', 'rejected')),
    ADD COLUMN decided_by uuid,
    ADD COLUMN decided_at timestamptz,
    ADD CONSTRAINT ingestion_job_decision_whole CHECK (
        (decision IS NULL) = (decided_by IS NULL) AND (decision IS NULL) = (decided_at IS NULL)),
    ADD CONSTRAINT ingestion_job_held_draft CHECK (status <> 'held' OR (
        findings IS NOT NULL AND document_id IS NOT NULL AND document_version_id IS NOT NULL
        AND decision IS NULL)),
    ADD CONSTRAINT ingestion_job_rejected_decided CHECK (
        status <> 'rejected' OR decision IS NOT DISTINCT FROM 'rejected');

-- The held list of one organisation, most recently held first.
CREATE INDEX ingestion_job_held
    ON knowledge.ingestion_job (org_id, finished_at DESC, id DESC) WHERE status = 'held';

-- The worker's exit for a held document. The caller wrote the version, its clauses and its
-- chunks as drafts in this transaction. FALSE = the job was reaped and handed on; the caller
-- must roll back its writes.
CREATE FUNCTION knowledge.hold_ingestion_job(p_job uuid, p_worker text, p_version uuid,
                                             p_chunks int, p_findings jsonb)
RETURNS boolean LANGUAGE plpgsql VOLATILE AS $$
DECLARE v_document uuid;
BEGIN
    SELECT v.document_id INTO v_document FROM knowledge.document_version v
     WHERE v.id = p_version AND v.status = 'draft';
    -- A held document must stay out of search: nothing but drafts may hang off the version.
    IF v_document IS NULL
       OR EXISTS (SELECT 1 FROM knowledge.chunk c
                   WHERE c.document_version_id = p_version AND c.status <> 'draft')
       OR EXISTS (SELECT 1 FROM knowledge.clause c
                   WHERE c.document_version_id = p_version AND c.status <> 'draft') THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'hold_ingestion_job: the version and all of its chunks must be drafts';
    END IF;
    UPDATE knowledge.ingestion_job
       SET status = 'held', document_id = v_document, document_version_id = p_version,
           chunk_count = p_chunks, findings = p_findings, error_code = 'low_quality',
           failure_detail = 'digit_mismatch', failure_retryable = false,
           finished_at = clock_timestamp(), locked_by = NULL, locked_at = NULL
     WHERE id = p_job AND status = 'running' AND locked_by = p_worker;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    -- Four eyes: remember who started the ingestion, so that person cannot accept it.
    UPDATE knowledge.document_version v SET uploaded_by = j.created_by
      FROM knowledge.ingestion_job j
     WHERE j.id = p_job AND v.id = p_version AND j.created_by IS NOT NULL;
    RETURN true;
END $$;

-- A knowledge owner accepts a held document: the draft becomes the version in force, as
-- written. Returns 'accepted', or why not: 'not_found', 'not_held', 'self_approval' (the
-- uploader may not approve), 'version_superseded' (a newer version of the document came into
-- force after this one was held) or 'window_ended' (its period in force is already over).
CREATE FUNCTION knowledge.accept_held_ingestion(p_job uuid) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_org uuid := ops.current_org();
    v_user uuid := ops.current_user_id();
    j knowledge.ingestion_job;
    v knowledge.document_version;
    v_current uuid;
    v_current_starts timestamptz;
    v_start timestamptz;
    v_end timestamptz;
BEGIN
    IF v_org IS NULL OR v_user IS NULL OR NOT ops.has_role('knowledge_owner') THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'accept_held_ingestion: only a knowledge owner of the organisation decides';
    END IF;
    SELECT * INTO j FROM knowledge.ingestion_job WHERE id = p_job AND org_id = v_org FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'not_found';
    END IF;
    IF j.status <> 'held' THEN
        RETURN 'not_held';
    END IF;
    -- The row publishers lock, so a publish and an accept of one document never interleave.
    PERFORM 1 FROM knowledge.document WHERE id = j.document_id AND org_id = v_org FOR UPDATE;
    SELECT * INTO v FROM knowledge.document_version
     WHERE id = j.document_version_id AND org_id = v_org AND status = 'draft' FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '55000',
            MESSAGE = 'accept_held_ingestion: the held draft is missing';
    END IF;
    IF v.uploaded_by IS NOT DISTINCT FROM v_user THEN
        RETURN 'self_approval';
    END IF;
    -- A version numbered after the draft was written after it. If one of those is or was in
    -- force, accepting would put older content over newer.
    IF EXISTS (SELECT 1 FROM knowledge.document_version n
                WHERE n.document_id = v.document_id AND n.version_no > v.version_no
                  AND n.status IN ('effective', 'superseded')) THEN
        RETURN 'version_superseded';
    END IF;
    -- A requested date stands. Without one a publish starts "now", and for a held document
    -- "now" is the acceptance: it was not in force while it waited.
    v_start := CASE WHEN j.effective_from IS NULL THEN clock_timestamp() ELSE lower(v.valid) END;
    v_end := upper(v.valid);
    IF v_end IS NOT NULL AND v_end <= v_start THEN
        RETURN 'window_ended';
    END IF;
    SELECT c.id, lower(c.valid) INTO v_current, v_current_starts
      FROM knowledge.document_version c
     WHERE c.document_id = v.document_id AND c.status = 'effective'
     ORDER BY lower(c.valid) DESC LIMIT 1;
    IF v_current IS NOT NULL THEN
        IF v_start <= v_current_starts THEN  -- publish_version's own rule: never back-date
            RETURN 'version_superseded';
        END IF;
        UPDATE knowledge.document_version SET valid = tstzrange(lower(valid), v_start)
         WHERE id = v_current AND status = 'effective'
           AND (upper_inf(valid) OR upper(valid) > v_start);
        UPDATE knowledge.chunk SET valid = tstzrange(lower(valid), v_start)
         WHERE document_version_id = v_current AND status = 'effective'
           AND (upper_inf(valid) OR upper(valid) > v_start);
        UPDATE knowledge.clause SET valid = tstzrange(lower(valid), v_start)
         WHERE document_id = v.document_id AND status = 'effective'
           AND (upper_inf(valid) OR upper(valid) > v_start);
    END IF;
    UPDATE knowledge.document_version
       SET status = 'effective', valid = tstzrange(v_start, v_end), approved_by = v_user,
           approved_at = clock_timestamp()
     WHERE id = v.id;
    UPDATE knowledge.clause SET status = 'effective', valid = tstzrange(v_start, v_end)
     WHERE document_version_id = v.id AND status = 'draft';
    UPDATE knowledge.chunk SET status = 'effective', valid = tstzrange(v_start, v_end)
     WHERE document_version_id = v.id AND status = 'draft';
    UPDATE knowledge.ingestion_job
       SET status = 'done', decision = 'accepted', decided_by = v_user,
           decided_at = clock_timestamp(), finished_at = clock_timestamp(),
           error_code = NULL, failure_detail = NULL, failure_retryable = NULL
     WHERE id = j.id;
    INSERT INTO ops.outbox (org_id, topic, payload)
    VALUES (v_org, 'audit.ingestion_accepted', jsonb_build_object(
        'job_id', j.id, 'document_id', v.document_id, 'document_version_id', v.id,
        'chunk_count', j.chunk_count, 'finding_count', jsonb_array_length(j.findings),
        'actor_id', v_user));
    RETURN 'accepted';
END $$;

-- A knowledge owner rejects a held document: its chunks and clauses are deleted (they were
-- never retrievable, so nothing cites them), the version stays as a withdrawn tombstone.
-- Returns 'rejected', 'not_found' or 'not_held'.
CREATE FUNCTION knowledge.reject_held_ingestion(p_job uuid) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_org uuid := ops.current_org();
    v_user uuid := ops.current_user_id();
    j knowledge.ingestion_job;
BEGIN
    IF v_org IS NULL OR v_user IS NULL OR NOT ops.has_role('knowledge_owner') THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'reject_held_ingestion: only a knowledge owner of the organisation decides';
    END IF;
    SELECT * INTO j FROM knowledge.ingestion_job WHERE id = p_job AND org_id = v_org FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'not_found';
    END IF;
    IF j.status <> 'held' THEN
        RETURN 'not_held';
    END IF;
    DELETE FROM knowledge.chunk
     WHERE document_version_id = j.document_version_id AND org_id = v_org AND status = 'draft';
    DELETE FROM knowledge.clause
     WHERE document_version_id = j.document_version_id AND org_id = v_org AND status = 'draft';
    UPDATE knowledge.document_version SET status = 'withdrawn'
     WHERE id = j.document_version_id AND org_id = v_org AND status = 'draft';
    UPDATE knowledge.ingestion_job
       SET status = 'rejected', decision = 'rejected', decided_by = v_user,
           decided_at = clock_timestamp(), finished_at = clock_timestamp()
     WHERE id = j.id;
    INSERT INTO ops.outbox (org_id, topic, payload)
    VALUES (v_org, 'audit.ingestion_rejected', jsonb_build_object(
        'job_id', j.id, 'document_id', j.document_id,
        'document_version_id', j.document_version_id, 'chunk_count', j.chunk_count,
        'finding_count', jsonb_array_length(j.findings), 'actor_id', v_user));
    RETURN 'rejected';
END $$;
"""

COMMENTS: dict[str, str] = {
    "findings": "ORG: held tables as page, box and counts; numbers only, never document text",
    "decision": "ORG: accepted or rejected, once a knowledge owner decided a held job",
    "decided_by": "PER: knowledge owner who decided; from the verified session (I-2)",
    "decided_at": "AUD: decision time",
}

ORG = "org_id = (SELECT ops.current_org())"
REVIEWED = ("ingestion_job", "document", "document_version", "clause", "chunk")
SHAPE = "knowledge.valid_held_findings(jsonb)"
HOLD = "knowledge.hold_ingestion_job(uuid, text, uuid, int, jsonb)"
DECIDE = ("knowledge.accept_held_ingestion(uuid)", "knowledge.reject_held_ingestion(uuid)")

DOWNGRADE = """
DROP FUNCTION knowledge.accept_held_ingestion(uuid);
DROP FUNCTION knowledge.reject_held_ingestion(uuid);
DROP FUNCTION knowledge.hold_ingestion_job(uuid, text, uuid, int, jsonb);
DROP INDEX knowledge.ingestion_job_held;

-- A held job goes back to what it was before this migration: a refused document. The owner of
-- a table is not exempt from forced row-level security, so it is lifted for these statements.
ALTER TABLE knowledge.ingestion_job NO FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.document_version NO FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.clause NO FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.chunk NO FORCE ROW LEVEL SECURITY;
DELETE FROM knowledge.chunk c USING knowledge.ingestion_job j
 WHERE j.status = 'held' AND c.document_version_id = j.document_version_id AND c.status = 'draft';
DELETE FROM knowledge.clause c USING knowledge.ingestion_job j
 WHERE j.status = 'held' AND c.document_version_id = j.document_version_id AND c.status = 'draft';
UPDATE knowledge.document_version v SET status = 'withdrawn' FROM knowledge.ingestion_job j
 WHERE j.status = 'held' AND v.id = j.document_version_id AND v.status = 'draft';
UPDATE knowledge.ingestion_job SET status = 'quarantined' WHERE status IN ('held', 'rejected');
ALTER TABLE knowledge.chunk FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.clause FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.document_version FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.ingestion_job FORCE ROW LEVEL SECURITY;

ALTER TABLE knowledge.ingestion_job
    DROP CONSTRAINT ingestion_job_rejected_decided,
    DROP CONSTRAINT ingestion_job_held_draft,
    DROP CONSTRAINT ingestion_job_decision_whole,
    DROP CONSTRAINT ingestion_job_status_check;
ALTER TABLE knowledge.ingestion_job
    DROP COLUMN findings, DROP COLUMN decision, DROP COLUMN decided_by, DROP COLUMN decided_at;
ALTER TABLE knowledge.ingestion_job ADD CONSTRAINT ingestion_job_status_check
    CHECK (status IN ('queued', 'running', 'failed', 'done', 'quarantined'));
DROP FUNCTION knowledge.valid_held_findings(jsonb);
"""


def upgrade() -> None:
    op.execute(UPGRADE)
    for column, comment in COMMENTS.items():
        quoted = comment.replace("'", "''")
        op.execute(f"COMMENT ON COLUMN knowledge.ingestion_job.{column} IS '{quoted}'")

    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{REVIEWER}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {REVIEWER} NOLOGIN; END IF; END $$"
    )
    # The CHECK on `findings` runs with the rights of whoever writes the row.
    op.execute(f"REVOKE EXECUTE ON FUNCTION {SHAPE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SHAPE} TO utinix_api, utinix_worker, {REVIEWER}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION {HOLD} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {HOLD} TO utinix_worker")

    # What the two decisions change, and nothing else. `created_at` on document is never
    # written: SELECT ... FOR UPDATE, the lock publishers take, needs UPDATE on one column.
    op.execute(f"GRANT USAGE ON SCHEMA ops, knowledge TO {REVIEWER}")
    op.execute(
        "GRANT EXECUTE ON FUNCTION ops.current_org(), ops.current_user_id(), "
        f"ops.current_roles(), ops.has_role(text), ops.uuid7() TO {REVIEWER}"
    )
    op.execute(
        "GRANT SELECT, UPDATE (status, decision, decided_by, decided_at, finished_at, "
        f"error_code, failure_detail, failure_retryable) ON knowledge.ingestion_job TO {REVIEWER}"
    )
    op.execute(f"GRANT SELECT, UPDATE (created_at) ON knowledge.document TO {REVIEWER}")
    op.execute(
        "GRANT SELECT, UPDATE (status, valid, approved_by, approved_at) "
        f"ON knowledge.document_version TO {REVIEWER}"
    )
    op.execute(
        "GRANT SELECT, DELETE, UPDATE (status, valid) ON knowledge.clause, knowledge.chunk "
        f"TO {REVIEWER}"
    )
    op.execute(f"GRANT INSERT ON ops.outbox TO {REVIEWER}")
    for table in REVIEWED:
        op.execute(
            f"CREATE POLICY {table}_held_review ON knowledge.{table} TO {REVIEWER} "
            f"USING ({ORG}) WITH CHECK ({ORG})"
        )
    op.execute(
        f"CREATE POLICY outbox_held_reviewer ON ops.outbox FOR INSERT TO {REVIEWER} "
        f"WITH CHECK ({ORG})"
    )
    for fn in DECIDE:
        op.execute(f"ALTER FUNCTION {fn} OWNER TO {REVIEWER}")
        op.execute(f"REVOKE EXECUTE ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO utinix_api")


def downgrade() -> None:
    op.execute("DROP POLICY outbox_held_reviewer ON ops.outbox")
    for table in REVIEWED:
        op.execute(f"DROP POLICY {table}_held_review ON knowledge.{table}")
    op.execute(DOWNGRADE)
    # Roles are cluster-wide and may be shared by other databases: the role stays, its rights go.
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA knowledge FROM {REVIEWER}")
    op.execute(f"REVOKE ALL ON ops.outbox FROM {REVIEWER}")
    op.execute(f"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ops FROM {REVIEWER}")
    op.execute(f"REVOKE ALL ON SCHEMA ops, knowledge FROM {REVIEWER}")
