"""knowledge ingestion queue: AD-KN-13 first-read pipeline and KN-06

Verity V0005's queue, scoped by org: claim with SKIP LOCKED, heartbeat, exponential backoff,
stale-lock reaper. Errors are stored as codes, never messages (they could quote content).
Admins see job progress; only the worker runs the queue.
"""

from __future__ import annotations

from alembic import op

revision: str = "0007_ingestion_queue"
down_revision: str | None = "0006_knowledge_metadata"

DDL = r"""
CREATE TABLE knowledge.ingestion_job (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    document_id uuid NOT NULL REFERENCES knowledge.document (id),
    object_id uuid NOT NULL REFERENCES storage.stored_object (id),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'failed', 'done')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    run_after timestamptz NOT NULL DEFAULT now(),
    locked_by text CHECK (length(locked_by) <= 200),
    locked_at timestamptz,
    error_code text CHECK (error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    document_version_id uuid REFERENCES knowledge.document_version (id),
    chunk_count integer CHECK (chunk_count >= 0),
    created_by uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CHECK ((status = 'running') = (locked_by IS NOT NULL AND locked_at IS NOT NULL))
);
CREATE INDEX ingestion_job_claimable ON knowledge.ingestion_job (run_after) WHERE status = 'queued';
CREATE INDEX ingestion_job_running ON knowledge.ingestion_job (locked_at) WHERE status = 'running';

CREATE FUNCTION knowledge.ingestion_backoff(p_attempts int) RETURNS interval
LANGUAGE sql IMMUTABLE AS $$
    SELECT make_interval(secs => least(900, 30 * power(2, greatest(p_attempts, 1) - 1))) $$;

CREATE FUNCTION knowledge.claim_ingestion_job(p_worker text)
RETURNS SETOF knowledge.ingestion_job LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF p_worker IS NULL OR length(p_worker) NOT BETWEEN 1 AND 200 THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'claim_ingestion_job: worker id required';
    END IF;
    RETURN QUERY
    UPDATE knowledge.ingestion_job j
       SET status = 'running', attempts = j.attempts + 1, locked_by = p_worker,
           locked_at = clock_timestamp(), error_code = NULL
     WHERE j.id = (SELECT q.id FROM knowledge.ingestion_job q
                    WHERE q.status = 'queued' AND q.run_after <= clock_timestamp()
                    ORDER BY q.run_after, q.id LIMIT 1 FOR UPDATE SKIP LOCKED)
    RETURNING j.*;
END $$;

CREATE FUNCTION knowledge.heartbeat_ingestion_job(p_job uuid, p_worker text)
RETURNS boolean LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    UPDATE knowledge.ingestion_job SET locked_at = clock_timestamp()
     WHERE id = p_job AND status = 'running' AND locked_by = p_worker;
    RETURN FOUND;
END $$;

-- FALSE = the job was reaped and handed on; the caller must roll back its writes.
CREATE FUNCTION knowledge.complete_ingestion_job(p_job uuid, p_worker text, p_version uuid,
                                                 p_chunks int)
RETURNS boolean LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    UPDATE knowledge.ingestion_job
       SET status = 'done', document_version_id = p_version, chunk_count = p_chunks,
           finished_at = clock_timestamp(), locked_by = NULL, locked_at = NULL
     WHERE id = p_job AND status = 'running' AND locked_by = p_worker;
    RETURN FOUND;
END $$;

CREATE FUNCTION knowledge.fail_ingestion_job(p_job uuid, p_worker text, p_error_code text)
RETURNS text LANGUAGE plpgsql VOLATILE AS $$
#variable_conflict use_column
DECLARE v_status text;
BEGIN
    UPDATE knowledge.ingestion_job j
       SET status = CASE WHEN j.attempts >= j.max_attempts THEN 'failed' ELSE 'queued' END,
           run_after = CASE WHEN j.attempts >= j.max_attempts THEN j.run_after
                            ELSE clock_timestamp() + knowledge.ingestion_backoff(j.attempts) END,
           finished_at = CASE WHEN j.attempts >= j.max_attempts THEN clock_timestamp() END,
           error_code = p_error_code, locked_by = NULL, locked_at = NULL
     WHERE j.id = p_job AND j.status = 'running' AND j.locked_by = p_worker
    RETURNING j.status INTO v_status;
    RETURN v_status;
END $$;

CREATE FUNCTION knowledge.reap_stale_ingestion_jobs(p_stale_after interval)
RETURNS integer LANGUAGE plpgsql VOLATILE AS $$
DECLARE v_count integer;
BEGIN
    IF p_stale_after IS NULL OR p_stale_after <= interval '0' THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'reap: interval must be positive';
    END IF;
    WITH stale AS (SELECT id FROM knowledge.ingestion_job
                    WHERE status = 'running' AND locked_at < clock_timestamp() - p_stale_after
                    FOR UPDATE SKIP LOCKED)
    UPDATE knowledge.ingestion_job j
       SET status = CASE WHEN j.attempts >= j.max_attempts THEN 'failed' ELSE 'queued' END,
           run_after = clock_timestamp(), error_code = 'worker_lost',
           finished_at = CASE WHEN j.attempts >= j.max_attempts THEN clock_timestamp() END,
           locked_by = NULL, locked_at = NULL
      FROM stale WHERE j.id = stale.id;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END $$;
"""

COMMENTS: dict[str, str] = {
    "id": "ORG: UUIDv7 identifier",
    "org_id": "ORG: owning organisation; RLS key",
    "document_id": "ORG: document being ingested",
    "object_id": "ORG: stored_object with the uploaded file",
    "status": "ORG: queued, running, failed or done",
    "attempts": "ORG: attempts so far",
    "max_attempts": "ORG: attempts before the job fails",
    "run_after": "ORG: earliest next attempt (backoff)",
    "locked_by": "ORG: worker instance holding the job",
    "locked_at": "ORG: last heartbeat",
    "error_code": "ORG: failure class; never a message (it could quote content)",
    "document_version_id": "ORG: version produced when done",
    "chunk_count": "ORG: chunks written when done",
    "created_by": "PER: admin who started the ingestion",
    "created_at": "AUD: job creation time",
    "finished_at": "AUD: time the job ended (done or failed)",
}

ORG = "org_id = (SELECT ops.current_org())"
ADMIN = "((SELECT ops.has_role('knowledge_owner')) OR (SELECT ops.has_role('platform_admin')))"
READER = f"({ADMIN} OR (SELECT ops.has_role('auditor')))"
QUEUE = (
    "claim_ingestion_job(text)",
    "heartbeat_ingestion_job(uuid, text)",
    "complete_ingestion_job(uuid, text, uuid, int)",
    "fail_ingestion_job(uuid, text, text)",
    "reap_stale_ingestion_jobs(interval)",
    "ingestion_backoff(int)",
)


def upgrade() -> None:
    op.execute(DDL)
    for column, comment in COMMENTS.items():
        quoted = comment.replace("'", "''")
        op.execute(f"COMMENT ON COLUMN knowledge.ingestion_job.{column} IS '{quoted}'")

    op.execute("GRANT SELECT, INSERT, UPDATE ON knowledge.ingestion_job TO utinix_worker")
    op.execute("GRANT SELECT, INSERT ON knowledge.ingestion_job TO utinix_api")
    for fn in QUEUE:
        op.execute(f"REVOKE EXECUTE ON FUNCTION knowledge.{fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION knowledge.{fn} TO utinix_worker")

    op.execute("ALTER TABLE knowledge.ingestion_job ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE knowledge.ingestion_job FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY ingestion_job_worker ON knowledge.ingestion_job TO utinix_worker "
        f"USING ({ORG}) WITH CHECK ({ORG})"
    )
    op.execute(
        "CREATE POLICY ingestion_job_admin_read ON knowledge.ingestion_job FOR SELECT "
        f"TO utinix_api USING ({ORG} AND {READER})"
    )
    op.execute(
        "CREATE POLICY ingestion_job_admin_insert ON knowledge.ingestion_job FOR INSERT "
        f"TO utinix_api WITH CHECK ({ORG} AND {ADMIN} AND status = 'queued' AND attempts = 0)"
    )


def downgrade() -> None:
    for fn in QUEUE:  # functions first: claim_ingestion_job returns the table's row type
        op.execute(f"DROP FUNCTION knowledge.{fn}")
    op.execute("DROP TABLE knowledge.ingestion_job")
