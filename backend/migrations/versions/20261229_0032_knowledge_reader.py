"""What an employee may see of Knowledge: their collections, the files, how each was read (#167)

`knowledge.readable_collections()` and `knowledge.readable_documents()` answer for the request
context's organisation and groups (I-2, I-5). A collection is listed when its audience shares a
group with the caller. A file is listed when, besides, one of its passages in force does: the
rule of `retrieval.search_chunks`, so nothing is named that a search could not find. A role
opens nothing. Refused, held, ended and future versions, and their file names, never appear.

SECURITY DEFINER, owned by the new `utinix_knowledge_reader`, which cannot log in and may read
the columns named below: never a passage's text. `utinix_api` gains EXECUTE only; an employee
still has no read on `read_report` or `ingestion_job`.

Adds only. The two indexes are built in the migration's transaction, so writes to `chunk` and
`ingestion_job` wait meanwhile: stop the Lens worker first where there are many passages.
"""

from __future__ import annotations

from alembic import op

revision: str = "0032_knowledge_reader"
down_revision: str | None = "0031_read_quality"
branch_labels: str | None = None
depends_on: str | None = None

READER = "utinix_knowledge_reader"  # owns the two functions; no login, no other rights

UPGRADE = r"""
-- The passages of a version, and the job that published it: both were scans of the whole table.
CREATE INDEX chunk_document_version ON knowledge.chunk (document_version_id);
CREATE INDEX ingestion_job_published ON knowledge.ingestion_job
    ((coalesce(replaces_version, document_version_id)), created_at DESC) WHERE status = 'done';

CREATE FUNCTION knowledge.readable_documents(p_collection uuid DEFAULT NULL)
RETURNS TABLE (collection_id uuid, document_id uuid, name text, source_ext text,
    version_no integer, effective_from timestamptz, reading_job uuid, kind text, pages integer,
    parts integer, clean integer, tables integer, tables_clean integer, scripts text[],
    concerns jsonb, accepted_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT c.id, d.id, coalesce(o.display_name, d.title), j.source_ext, v.version_no,
           lower(v.valid), r.job_id, r.kind, r.pages, r.parts, r.clean, r.tables,
           r.tables_clean, r.scripts, r.concerns, r.accepted_at
      FROM knowledge.collection c
      JOIN knowledge.document d ON d.collection_id = c.id AND d.org_id = c.org_id
      JOIN LATERAL (
            SELECT dv.id, dv.version_no, dv.valid FROM knowledge.document_version dv
             WHERE dv.document_id = d.id AND dv.status = 'effective' AND dv.valid @> now()
             ORDER BY dv.version_no DESC LIMIT 1) v ON true
      -- The job that published this version, or that read it again; never a newer file's.
      LEFT JOIN LATERAL (
            SELECT ij.id, ij.object_id, ij.source_ext FROM knowledge.ingestion_job ij
             WHERE ij.status = 'done'
               AND coalesce(ij.replaces_version, ij.document_version_id) = v.id
             ORDER BY ij.created_at DESC, ij.id DESC LIMIT 1) j ON true
      LEFT JOIN storage.stored_object o ON o.id = j.object_id
      LEFT JOIN knowledge.read_report r ON r.job_id = j.id
     WHERE c.org_id = ops.current_org() AND c.status = 'active'
       AND c.default_audience && ops.current_groups()
       AND (p_collection IS NULL OR c.id = p_collection)
       AND EXISTS (SELECT 1 FROM knowledge.chunk k
                    WHERE k.document_version_id = v.id AND k.org_id = c.org_id
                      AND k.audience && ops.current_groups()
                      AND k.status = 'effective' AND k.valid @> now())
$$;

CREATE FUNCTION knowledge.readable_collections(p_collection uuid DEFAULT NULL)
RETURNS TABLE (id uuid, name text, owned boolean, documents bigint, parts bigint, clean bigint,
    tables bigint, tables_clean bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT c.id, c.name, ops.has_role('knowledge_owner'), count(x.document_id),
           coalesce(sum(x.parts), 0), coalesce(sum(x.clean), 0),
           coalesce(sum(x.tables), 0), coalesce(sum(x.tables_clean), 0)
      FROM knowledge.collection c
      LEFT JOIN knowledge.readable_documents(p_collection) x ON x.collection_id = c.id
     WHERE c.org_id = ops.current_org() AND c.status = 'active'
       AND c.default_audience && ops.current_groups()
       AND (p_collection IS NULL OR c.id = p_collection)
     GROUP BY c.id, c.name
$$;
"""

ORG = "org_id = (SELECT ops.current_org())"
AUDIENCE = "&& (SELECT ops.current_groups())"
# What each table shows the functions' owner. Row-level security repeats the functions' rule.
SEEN: dict[str, tuple[str, str]] = {
    "knowledge.collection": (
        "id, org_id, name, status, default_audience",
        f"{ORG} AND default_audience {AUDIENCE}",
    ),
    "knowledge.document": ("id, org_id, collection_id, title", ORG),
    "knowledge.document_version": ("id, org_id, document_id, version_no, status, valid", ORG),
    "knowledge.chunk": (
        "org_id, document_version_id, audience, status, valid",
        f"{ORG} AND audience {AUDIENCE}",
    ),
    "knowledge.ingestion_job": (
        "id, org_id, object_id, source_ext, status, created_at, replaces_version, "
        "document_version_id",
        ORG,
    ),
    "knowledge.read_report": (
        "job_id, org_id, kind, pages, parts, clean, tables, tables_clean, scripts, concerns, "
        "accepted_at",
        ORG,
    ),
    "storage.stored_object": ("id, org_id, display_name", ORG),
}
FUNCTIONS = ("knowledge.readable_collections(uuid)", "knowledge.readable_documents(uuid)")
CONTEXT = "ops.current_org(), ops.current_groups(), ops.current_roles(), ops.has_role(text)"


def upgrade() -> None:
    op.execute(UPGRADE)
    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{READER}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {READER} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT USAGE ON SCHEMA ops, knowledge, storage TO {READER}")
    op.execute(f"GRANT EXECUTE ON FUNCTION {CONTEXT} TO {READER}")
    for table, (columns, visible) in SEEN.items():
        op.execute(f"GRANT SELECT ({columns}) ON {table} TO {READER}")
        op.execute(
            f"CREATE POLICY {table.split('.')[1]}_employee_read ON {table} FOR SELECT "
            f"TO {READER} USING ({visible})"
        )
    for fn in FUNCTIONS:
        op.execute(f"ALTER FUNCTION {fn} OWNER TO {READER}")
        op.execute(f"REVOKE EXECUTE ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO utinix_api")


def downgrade() -> None:
    for fn in FUNCTIONS:
        op.execute(f"DROP FUNCTION {fn}")
    # Roles are cluster-wide and may be shared by other databases: the role stays, its rights go.
    for table, (columns, _) in SEEN.items():
        op.execute(f"DROP POLICY {table.split('.')[1]}_employee_read ON {table}")
        op.execute(f"REVOKE SELECT ({columns}) ON {table} FROM {READER}")  # noqa: S608 - constants
    op.execute(f"REVOKE EXECUTE ON FUNCTION {CONTEXT} FROM {READER}")
    op.execute(f"REVOKE USAGE ON SCHEMA ops, knowledge, storage FROM {READER}")
    op.execute("DROP INDEX knowledge.ingestion_job_published")
    op.execute("DROP INDEX knowledge.chunk_document_version")
