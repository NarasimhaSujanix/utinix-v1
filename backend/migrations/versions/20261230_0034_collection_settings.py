"""Collection settings from the New collection wizard, and a hold for personal data (AD-KN-02)

The wizard's six steps were accepted and ignored by `POST /admin/v1/collections`. Now they are
stored on `knowledge.collection` and enforced:

- `department_id`: one of the organisation's departments (`identity.department`), or none. The
  foreign key carries `org_id`, so it can never name another organisation's department.
- `include_extensions`, `exclude_patterns`, `max_file_bytes`, `skip_duplicates`: what the API
  admits into the collection at `POST /admin/v1/ingestions`, before a job exists. An empty
  extension list is "every type the Knowledge intake admits" (collections made before this);
  no size is Vault's own cap; duplicates were always kept, so existing collections keep them.
- `personal_data`: `mask` publishes as before (Aadhaar, phone and consumer numbers are always
  masked, I-6); `hold` keeps a document in which Shield masked anything out of search until a
  knowledge owner other than the uploader accepts it, through the held flow of ADR 0032.
- `reading_profile`: the Lens profile; only `knowledge` exists for collections.
- `effective_from_rule`: where a version's first day in force comes from when the request has
  none: the document's own date, else when it is read (`document`, Lens's behaviour until now),
  the day of the upload (`upload`), or the request must carry it (`per_file`).

The held flow gains a second reason. `hold_ingestion_job` with NULL findings holds a job for
personal data: `error_code` `personal_data`, detail `personal_data_review`, no findings. The
held-draft constraint accepts exactly that pair without findings; a digit-mismatch hold still
needs them. Accepting and rejecting are unchanged (their audit rows count NULL findings as
none).

Every new column is ORG: settings, never user text (the leave-out patterns are the owner's
globs, not document content). The API inserts them under its existing table-level grant and
the `collection_admin_insert` policy (I-5); nothing logs them.

Revision: chains from `0033_knowledge_readers` (#709, open when this was written).
"""

from __future__ import annotations

from alembic import op

revision: str = "0034_collection_settings"
down_revision: str | None = "0033_knowledge_readers"
branch_labels: str | None = None
depends_on: str | None = None

DDL = r"""
ALTER TABLE knowledge.collection
    ADD COLUMN department_id uuid,
    ADD COLUMN include_extensions text[] NOT NULL DEFAULT '{}'
        CONSTRAINT collection_include_extensions CHECK (
            cardinality(include_extensions) <= 32
            AND array_position(include_extensions, NULL) IS NULL
            AND array_to_string(include_extensions, ',') ~ '^([a-z0-9]{1,10}(,|$))*$'),
    ADD COLUMN exclude_patterns text[] NOT NULL DEFAULT '{}'
        CONSTRAINT collection_exclude_patterns CHECK (
            cardinality(exclude_patterns) <= 20
            AND array_position(exclude_patterns, NULL) IS NULL
            AND array_position(exclude_patterns, '') IS NULL
            AND strpos(array_to_string(exclude_patterns, ''), ',') = 0
            AND length(array_to_string(exclude_patterns, '')) <= 2000),
    ADD COLUMN max_file_bytes bigint
        -- 200 MiB: utinix.api.knowledge_uploads.MAX_KNOWLEDGE_BYTES
        CONSTRAINT collection_max_file_bytes CHECK (max_file_bytes BETWEEN 1 AND 209715200),
    ADD COLUMN skip_duplicates boolean NOT NULL DEFAULT false,
    ADD COLUMN personal_data text NOT NULL DEFAULT 'mask'
        CONSTRAINT collection_personal_data CHECK (personal_data IN ('mask', 'hold')),
    ADD COLUMN reading_profile text NOT NULL DEFAULT 'knowledge'
        CONSTRAINT collection_reading_profile CHECK (reading_profile IN ('knowledge')),
    ADD COLUMN effective_from_rule text NOT NULL DEFAULT 'document'
        CONSTRAINT collection_effective_from_rule
            CHECK (effective_from_rule IN ('document', 'upload', 'per_file')),
    ADD CONSTRAINT collection_department FOREIGN KEY (org_id, department_id)
        REFERENCES identity.department (org_id, id);

ALTER TABLE knowledge.ingestion_job DROP CONSTRAINT ingestion_job_held_draft;
ALTER TABLE knowledge.ingestion_job ADD CONSTRAINT ingestion_job_held_draft CHECK (
    status <> 'held' OR (
        document_id IS NOT NULL AND document_version_id IS NOT NULL AND decision IS NULL
        AND (findings IS NOT NULL
             OR (error_code = 'personal_data' AND failure_detail = 'personal_data_review'))));

-- The worker's exit for a held document. The caller wrote the version, its clauses and its
-- chunks as drafts in this transaction. Findings: a digit mismatch (0022). NULL: personal data
-- in a collection that holds it for review. FALSE = the job was reaped and handed on; the
-- caller must roll back its writes.
CREATE OR REPLACE FUNCTION knowledge.hold_ingestion_job(p_job uuid, p_worker text,
                                                        p_version uuid, p_chunks int,
                                                        p_findings jsonb)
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
           chunk_count = p_chunks, findings = p_findings,
           error_code = CASE WHEN p_findings IS NULL THEN 'personal_data' ELSE 'low_quality' END,
           failure_detail = CASE WHEN p_findings IS NULL THEN 'personal_data_review'
                                 ELSE 'digit_mismatch' END,
           failure_retryable = false,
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
"""

COMMENTS: dict[str, str] = {
    "department_id": "ORG: department the collection belongs to (identity.department)",
    "include_extensions": "ORG: file extensions admitted; empty is every type Lens admits",
    "exclude_patterns": "ORG: file name globs refused at ingestion; owner settings, not content",
    "max_file_bytes": "ORG: largest file admitted, bytes; NULL is the object store cap",
    "skip_duplicates": "ORG: refuse a file whose SHA-256 is already in the collection",
    "personal_data": "ORG: mask (publish masked) or hold (owner review when anything masked)",
    "reading_profile": "ORG: Lens profile the documents are read with",
    "effective_from_rule": "ORG: where the effective date comes from: document, upload, per_file",
}

# The function as 0022 made it, for the downgrade.
HOLD_0022 = r"""
CREATE OR REPLACE FUNCTION knowledge.hold_ingestion_job(p_job uuid, p_worker text,
                                                        p_version uuid, p_chunks int,
                                                        p_findings jsonb)
RETURNS boolean LANGUAGE plpgsql VOLATILE AS $$
DECLARE v_document uuid;
BEGIN
    SELECT v.document_id INTO v_document FROM knowledge.document_version v
     WHERE v.id = p_version AND v.status = 'draft';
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
    UPDATE knowledge.document_version v SET uploaded_by = j.created_by
      FROM knowledge.ingestion_job j
     WHERE j.id = p_job AND v.id = p_version AND j.created_by IS NOT NULL;
    RETURN true;
END $$;
"""

# A job held for personal data goes back to what such a document was before: published is not
# safe to assume, so it becomes a quarantined refusal and its draft is removed, as 0022's
# downgrade does for every held job. The owner of a table is not exempt from forced row-level
# security, so it is lifted for these statements.
DOWNGRADE = r"""
ALTER TABLE knowledge.ingestion_job NO FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.document_version NO FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.clause NO FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.chunk NO FORCE ROW LEVEL SECURITY;
DELETE FROM knowledge.chunk c USING knowledge.ingestion_job j
 WHERE j.status = 'held' AND j.findings IS NULL
   AND c.document_version_id = j.document_version_id AND c.status = 'draft';
DELETE FROM knowledge.clause c USING knowledge.ingestion_job j
 WHERE j.status = 'held' AND j.findings IS NULL
   AND c.document_version_id = j.document_version_id AND c.status = 'draft';
UPDATE knowledge.document_version v SET status = 'withdrawn' FROM knowledge.ingestion_job j
 WHERE j.status = 'held' AND j.findings IS NULL
   AND v.id = j.document_version_id AND v.status = 'draft';
UPDATE knowledge.ingestion_job SET status = 'quarantined'
 WHERE status = 'held' AND findings IS NULL;
ALTER TABLE knowledge.chunk FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.clause FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.document_version FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge.ingestion_job FORCE ROW LEVEL SECURITY;

ALTER TABLE knowledge.ingestion_job DROP CONSTRAINT ingestion_job_held_draft;
ALTER TABLE knowledge.ingestion_job ADD CONSTRAINT ingestion_job_held_draft CHECK (
    status <> 'held' OR (findings IS NOT NULL AND document_id IS NOT NULL
                         AND document_version_id IS NOT NULL AND decision IS NULL));

ALTER TABLE knowledge.collection
    DROP CONSTRAINT collection_department,
    DROP COLUMN department_id,
    DROP COLUMN include_extensions,
    DROP COLUMN exclude_patterns,
    DROP COLUMN max_file_bytes,
    DROP COLUMN skip_duplicates,
    DROP COLUMN personal_data,
    DROP COLUMN reading_profile,
    DROP COLUMN effective_from_rule;
"""


def upgrade() -> None:
    op.execute(DDL)
    for column, comment in COMMENTS.items():
        quoted = comment.replace("'", "''")
        op.execute(f"COMMENT ON COLUMN knowledge.collection.{column} IS '{quoted}'")


def downgrade() -> None:
    op.execute(DOWNGRADE)
    op.execute(HOLD_0022)
