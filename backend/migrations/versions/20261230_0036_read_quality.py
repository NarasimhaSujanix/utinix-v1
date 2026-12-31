"""Read Quality: how well each file was read, and an owner's answer to it (KN-06)

Lens reports, for every file it opened, how much of it was read with nothing in doubt and which
pages to look at (docs/lens/read-quality.md). Until now that was known only while the job ran.

- `knowledge.read_report`: one row for each ingestion job, refused files included. Counts, page
  numbers and codes from closed sets; `valid_read_concerns` refuses anything else, so no word of
  a document can travel in it (I-1).
- `ingestion_job.replaces_version`: an owner had the file read again. The new reading takes the
  place of that version's passages; the version keeps its number and its period in force.
- `accept_reading` marks a report as looked at. `reread_document` queues the file again. Both are
  for a knowledge owner or platform admin of the organisation, who is the request context's user
  (I-2, I-5), and both leave an `ops.outbox` row in the same transaction. SECURITY DEFINER, owned
  by 0022's `utinix_held_reviewer`: the API gains no write grant on either table.

Reading needs a knowledge owner, platform admin or auditor, as for `ingestion_job`.

Adds only: no existing row changes. Chains from `0035_monitoring_reads`.
"""

from __future__ import annotations

from alembic import op

revision: str = "0036_read_quality"
down_revision: str | None = "0035_monitoring_reads"
branch_labels: str | None = None
depends_on: str | None = None

REVIEWER = "utinix_held_reviewer"  # from 0022: owns the owners' decisions; no login

UPGRADE = r"""
-- TRUE when p is a list of at most 500 concerns, each {"page": a page number or null,
-- "problem": a code from this closed set}. Bounds and codes are utinix.lens.ports'.
CREATE FUNCTION knowledge.valid_read_concerns(p jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE c jsonb;
BEGIN
    IF p IS NULL OR jsonb_typeof(p) <> 'array' OR jsonb_array_length(p) > 500 THEN
        RETURN false;
    END IF;
    FOR c IN SELECT jsonb_array_elements(p) LOOP
        IF jsonb_typeof(c) <> 'object' THEN
            RETURN false;
        END IF;
        IF (SELECT array_agg(key ORDER BY key COLLATE "C") FROM jsonb_object_keys(c) AS key)
           IS DISTINCT FROM ARRAY['page', 'problem'] THEN
            RETURN false;
        END IF;
        IF jsonb_typeof(c->'problem') <> 'string' OR (c->>'problem') NOT IN
               ('not_read', 'script_not_read', 'unsure', 'table_numbers', 'table_unchecked',
                'picture_not_read') THEN
            RETURN false;
        END IF;
        IF jsonb_typeof(c->'page') <> 'null' AND (jsonb_typeof(c->'page') <> 'number'
               OR (c->>'page') !~ '^[1-9][0-9]{0,5}$') THEN
            RETURN false;
        END IF;
    END LOOP;
    RETURN true;
END $$;

CREATE TABLE knowledge.read_report (
    job_id uuid PRIMARY KEY REFERENCES knowledge.ingestion_job (id) ON DELETE CASCADE,
    org_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('typed', 'scanned', 'spreadsheet', 'document')),
    pages integer CHECK (pages > 0),
    parts integer NOT NULL CHECK (parts > 0),
    clean integer NOT NULL,
    tables integer NOT NULL,
    tables_clean integer NOT NULL,
    scripts text[] NOT NULL,
    concerns jsonb NOT NULL CHECK (knowledge.valid_read_concerns(concerns)),
    created_at timestamptz NOT NULL DEFAULT now(),
    accepted_by uuid,
    accepted_at timestamptz,
    CONSTRAINT read_report_adds_up CHECK (
        clean BETWEEN 0 AND parts AND tables >= 0 AND tables_clean BETWEEN 0 AND tables),
    CONSTRAINT read_report_scripts CHECK (scripts <@ ARRAY['arabic', 'bengali', 'devanagari',
        'gujarati', 'gurmukhi', 'kannada', 'latin', 'malayalam', 'meetei_mayek', 'ol_chiki',
        'oriya', 'tamil', 'telugu']),
    CONSTRAINT read_report_accepted_whole CHECK ((accepted_by IS NULL) = (accepted_at IS NULL))
);
ALTER TABLE knowledge.read_report ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowledge.read_report FORCE ROW LEVEL SECURITY;

ALTER TABLE knowledge.ingestion_job
    ADD COLUMN replaces_version uuid REFERENCES knowledge.document_version (id);
-- The jobs of one document, newest first: what a collection's file list is made of.
CREATE INDEX ingestion_job_family
    ON knowledge.ingestion_job (org_id, collection_id, doc_family_id, created_at DESC);

-- Whether the caller may answer a report. Raises for anyone else.
CREATE FUNCTION knowledge.require_reading_owner() RETURNS void
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF ops.current_org() IS NULL OR ops.current_user_id() IS NULL
       OR NOT (ops.has_role('knowledge_owner') OR ops.has_role('platform_admin')) THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'read report: only a knowledge owner or platform admin decides';
    END IF;
END $$;

-- An owner looked at the pages and the reading is good enough. Returns 'accepted' (also when
-- it was already) or 'not_found'.
CREATE FUNCTION knowledge.accept_reading(p_job uuid) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_accepted timestamptz;
BEGIN
    PERFORM knowledge.require_reading_owner();
    SELECT accepted_at INTO v_accepted FROM knowledge.read_report
     WHERE job_id = p_job AND org_id = ops.current_org() FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'not_found';
    END IF;
    IF v_accepted IS NULL THEN
        UPDATE knowledge.read_report
           SET accepted_by = ops.current_user_id(), accepted_at = clock_timestamp()
         WHERE job_id = p_job;
        INSERT INTO ops.outbox (org_id, topic, payload)
        VALUES (ops.current_org(), 'audit.reading_accepted',
                jsonb_build_object('job_id', p_job, 'actor_id', ops.current_user_id()));
    END IF;
    RETURN 'accepted';
END $$;

-- An owner wants the file of a finished job read again. `outcome` is 'queued' with the new
-- job's id, or why not: 'not_found', 'busy' (the document has a job that is waiting, running
-- or held) or 'version_ended' (what this job published is no longer in force).
CREATE FUNCTION knowledge.reread_document(p_job uuid, OUT outcome text, OUT new_job uuid)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_org uuid := ops.current_org();
    j knowledge.ingestion_job;
    v_version uuid;
BEGIN
    PERFORM knowledge.require_reading_owner();
    SELECT * INTO j FROM knowledge.ingestion_job WHERE id = p_job AND org_id = v_org;
    IF NOT FOUND THEN
        outcome := 'not_found';
        RETURN;
    END IF;
    -- Two owners asking at once get one job: the second waits here and then finds the first's.
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'reread:' || coalesce(j.collection_id::text || ':' || j.doc_family_id, j.id::text), 0));
    -- Again, now that nobody else decides: the job may have published while this waited.
    SELECT * INTO j FROM knowledge.ingestion_job WHERE id = p_job AND org_id = v_org FOR UPDATE;
    IF EXISTS (SELECT 1 FROM knowledge.ingestion_job o
                WHERE o.org_id = v_org AND o.status IN ('queued', 'running', 'held')
                  AND (o.id = j.id OR (o.collection_id = j.collection_id
                                       AND o.doc_family_id = j.doc_family_id))) THEN
        outcome := 'busy';
        RETURN;
    END IF;
    -- A job that published names its version, and so does a re-read. One that found its text
    -- already stored is about the version then in force, and only while no newer file has
    -- published it: an old file must not take a new one's place. A refused file replaces nothing.
    IF j.status = 'done' OR j.replaces_version IS NOT NULL THEN
        v_version := coalesce(j.replaces_version, j.document_version_id, (
            SELECT v.id FROM knowledge.document_version v
              JOIN knowledge.document d ON d.id = v.document_id
             WHERE d.org_id = v_org AND d.collection_id = j.collection_id
               AND d.external_ref = j.doc_family_id AND v.status = 'effective'
               AND v.valid @> clock_timestamp() AND v.valid @> j.finished_at
               AND NOT EXISTS (SELECT 1 FROM knowledge.ingestion_job n
                                WHERE n.document_version_id = v.id AND n.replaces_version IS NULL
                                  AND n.finished_at > j.finished_at)
             LIMIT 1));
        IF NOT EXISTS (SELECT 1 FROM knowledge.document_version v
                        WHERE v.id = v_version AND v.org_id = v_org AND v.status = 'effective'
                          AND (upper_inf(v.valid) OR upper(v.valid) > clock_timestamp())) THEN
            outcome := 'version_ended';
            RETURN;
        END IF;
    END IF;
    INSERT INTO knowledge.ingestion_job (org_id, collection_id, object_id, doc_family_id,
        source_ext, effective_from, effective_to, max_attempts, created_by, replaces_version)
    VALUES (v_org, j.collection_id, j.object_id, j.doc_family_id, j.source_ext,
        j.effective_from, j.effective_to, j.max_attempts, ops.current_user_id(), v_version)
    RETURNING id INTO new_job;
    INSERT INTO ops.outbox (org_id, topic, payload)
    VALUES (v_org, 'audit.document_reread', jsonb_build_object(
        'job_id', p_job, 'new_job_id', new_job, 'document_version_id', v_version,
        'actor_id', ops.current_user_id()));
    outcome := 'queued';
END $$;
"""

TABLE_COMMENTS: dict[str, str] = {
    "job_id": "ORG: the ingestion job that read the file",
    "org_id": "ORG: owning organisation; RLS key",
    "kind": "ORG: what the file was to the reader: typed, scanned, spreadsheet or document",
    "pages": "ORG: page count; NULL for a file without pages",
    "parts": "ORG: pages and pictures there were to read",
    "clean": "ORG: parts read with nothing in doubt",
    "tables": "ORG: tables found",
    "tables_clean": "ORG: tables with no doubt about their numbers",
    "scripts": "ORG: writing systems found, from a closed list",
    "concerns": "ORG: page numbers and problem codes; never document text (I-1)",
    "created_at": "ORG: row creation time",
    "accepted_by": "PER: who accepted the reading; from the verified session (I-2)",
    "accepted_at": "AUD: when the reading was accepted",
}

ORG = "org_id = (SELECT ops.current_org())"
READERS = (
    "((SELECT ops.has_role('knowledge_owner')) OR (SELECT ops.has_role('platform_admin')) "
    "OR (SELECT ops.has_role('auditor')))"
)
SHAPE = "knowledge.valid_read_concerns(jsonb)"
CHECK = "knowledge.require_reading_owner()"
DECIDE = ("knowledge.accept_reading(uuid)", "knowledge.reread_document(uuid)")


def upgrade() -> None:
    op.execute(UPGRADE)
    for column, comment in TABLE_COMMENTS.items():
        op.execute(f"COMMENT ON COLUMN knowledge.read_report.{column} IS '{comment}'")
    op.execute(
        "COMMENT ON COLUMN knowledge.ingestion_job.replaces_version IS "
        "'ORG: the version an owner asked to have read again; NULL for a new file'"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE ON knowledge.read_report TO utinix_worker")
    op.execute("GRANT SELECT ON knowledge.read_report TO utinix_api")
    op.execute(
        f"CREATE POLICY read_report_worker ON knowledge.read_report TO utinix_worker "
        f"USING ({ORG}) WITH CHECK ({ORG})"
    )
    op.execute(
        f"CREATE POLICY read_report_admin_read ON knowledge.read_report FOR SELECT "
        f"TO utinix_api USING ({ORG} AND {READERS})"
    )

    op.execute(
        f"GRANT SELECT, UPDATE (accepted_by, accepted_at) ON knowledge.read_report TO {REVIEWER}"
    )
    op.execute(f"GRANT INSERT ON knowledge.ingestion_job TO {REVIEWER}")
    op.execute(
        f"CREATE POLICY read_report_review ON knowledge.read_report TO {REVIEWER} "
        f"USING ({ORG}) WITH CHECK ({ORG})"
    )
    # A CHECK runs with the rights of whoever writes the row.
    op.execute(f"REVOKE EXECUTE ON FUNCTION {SHAPE}, {CHECK} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SHAPE} TO utinix_worker, {REVIEWER}")
    op.execute(f"GRANT EXECUTE ON FUNCTION {CHECK} TO {REVIEWER}")
    for fn in DECIDE:
        op.execute(f"ALTER FUNCTION {fn} OWNER TO {REVIEWER}")
        op.execute(f"REVOKE EXECUTE ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO utinix_api")


def downgrade() -> None:
    for fn in (*DECIDE, CHECK):
        op.execute(f"DROP FUNCTION {fn}")
    op.execute(f"REVOKE INSERT ON knowledge.ingestion_job FROM {REVIEWER}")
    op.execute("DROP INDEX knowledge.ingestion_job_family")
    op.execute("ALTER TABLE knowledge.ingestion_job DROP COLUMN replaces_version")
    op.execute("DROP TABLE knowledge.read_report")
    op.execute(f"DROP FUNCTION {SHAPE}")
