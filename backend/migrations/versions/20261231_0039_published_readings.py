"""Read Quality for everyone who may read a document: the counts, and nothing else (KN-06)

The chat app's Knowledge section shows how well each file was read. Until now only a knowledge
owner, platform admin or auditor could read `knowledge.read_report` (0036), so an employee who
may read a document could not see whether it was read well.

`knowledge.published_readings(collection)` answers one row for each document of the collection
whose version in force has a reading: how many parts there were and how many were read with
nothing in doubt, the same for tables, and how many concerns no owner has accepted yet. It
answers only when the collection is active, in the caller's organisation, and its audience
overlaps the groups in the request context, the rule 0033 applies to the documents themselves
(I-5). No groups, no rows (fail closed). Roles change nothing.

The page numbers, the problem codes and who accepted a reading do not leave through it: those
stay with the owners. `utinix_api` gains no grant on `read_report` or `ingestion_job`.

SECURITY DEFINER, owned by 0022's `utinix_held_reviewer`, which already reads the job, document,
version and report rows of the caller's organisation. It gains what the audience test needs:
four columns of `knowledge.collection` and `ops.current_groups()`.

A function, a policy and grants only: no table or column changes. Chains from
`0038_question_flagged`.
"""

from __future__ import annotations

from alembic import op

revision: str = "0039_published_readings"
down_revision: str | None = "0038_question_flagged"
branch_labels: str | None = None
depends_on: str | None = None

REVIEWER = "utinix_held_reviewer"  # from 0022; no login
FUNCTION = "knowledge.published_readings(uuid)"
COLLECTION_COLUMNS = "id, org_id, status, default_audience"

# The reading of a version is of the last finished job that filled it: the one that published
# it, or a later re-read of it (`replaces_version`). Only the newest version in force counts.
UPGRADE = """
CREATE FUNCTION knowledge.published_readings(p_collection uuid)
RETURNS TABLE (document_id uuid, parts integer, clean integer, tables integer,
               tables_clean integer, to_check integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT DISTINCT ON (d.id) d.id, r.parts, r.clean, r.tables, r.tables_clean,
           CASE WHEN r.accepted_at IS NULL THEN jsonb_array_length(r.concerns) ELSE 0 END
      FROM knowledge.collection c
      JOIN knowledge.document d ON d.org_id = c.org_id AND d.collection_id = c.id
      JOIN knowledge.document_version v
        ON v.document_id = d.id AND v.status = 'effective' AND v.valid @> now()
      JOIN knowledge.ingestion_job k
        ON k.org_id = c.org_id AND k.collection_id = c.id AND k.status = 'done'
       AND coalesce(k.document_version_id, k.replaces_version) = v.id
      JOIN knowledge.read_report r ON r.job_id = k.id
     WHERE c.id = p_collection
       AND c.org_id = ops.current_org()
       AND c.status = 'active'
       AND c.default_audience && ops.current_groups()
       AND NOT EXISTS (SELECT 1 FROM knowledge.document_version newer
                        WHERE newer.document_id = d.id AND newer.status = 'effective'
                          AND newer.valid @> now() AND newer.version_no > v.version_no)
     ORDER BY d.id, k.created_at DESC, k.id DESC
$$;
"""


def upgrade() -> None:
    op.execute(f"GRANT SELECT ({COLLECTION_COLUMNS}) ON knowledge.collection TO {REVIEWER}")
    op.execute(
        f"CREATE POLICY collection_published_readings ON knowledge.collection FOR SELECT "
        f"TO {REVIEWER} USING (org_id = (SELECT ops.current_org()))"
    )
    op.execute(f"GRANT EXECUTE ON FUNCTION ops.current_groups() TO {REVIEWER}")
    op.execute(UPGRADE)
    op.execute(f"ALTER FUNCTION {FUNCTION} OWNER TO {REVIEWER}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO utinix_api")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION ops.current_groups() FROM {REVIEWER}")
    op.execute("DROP POLICY collection_published_readings ON knowledge.collection")
    op.execute(
        f"REVOKE SELECT ({COLLECTION_COLUMNS}) ON knowledge.collection FROM {REVIEWER}"  # noqa: S608 - constants
    )
