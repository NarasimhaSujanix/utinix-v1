"""retrieval function, roles, grants and RLS (KN-17, ADR 0006, ADR 0013)

The lexical leg uses Postgres full-text search (ts_rank_cd over a generated tsvector) until the
CNPG image with pg_textsearch BM25 is pinned; the swap only changes `lexical` below.
Roles are NOLOGIN privilege groups; deployment login roles are granted membership (CNPG managed
roles). The migrator must be a member of utinix_retrieval_owner to set the function owner.
"""

from __future__ import annotations

from alembic import op

revision: str = "0002_retrieval_function_roles"
down_revision: str | None = "0001_knowledge_core"

ROLES = ("utinix_api", "utinix_worker", "utinix_retrieval_owner")
KNOWLEDGE = ("collection", "document", "document_version", "clause", "chunk")
ORG = "org_id = nullif(current_setting('app.org_id', true), '')::uuid"
GROUPS = "string_to_array(nullif(current_setting('app.user_groups', true), ''), ',')"

SEARCH = """
CREATE FUNCTION retrieval.search_chunks(
    p_org uuid, p_groups text[], p_query text, p_dense vector(1024), p_as_of timestamptz,
    p_k integer DEFAULT 20
) RETURNS TABLE (
    chunk_id uuid, document_version_id uuid, clause_id uuid, content text, score double precision
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
SET hnsw.iterative_scan = strict_order
AS $fn$
#variable_conflict use_column
DECLARE
    depth integer := p_k * 5;  -- candidates per leg before fusion
BEGIN
    -- Fail closed on anything malformed: no rows, never an unfiltered read.
    IF p_org IS NULL OR p_as_of IS NULL OR p_k IS NULL OR p_k NOT BETWEEN 1 AND 100
       OR coalesce(cardinality(p_groups), 0) = 0
       OR EXISTS (SELECT 1 FROM unnest(p_groups) g WHERE g IS NULL OR g = '' OR strpos(g, ',') > 0)
    THEN
        RETURN;
    END IF;
    -- RLS backstop sees the same scope (transaction-local, never session-wide).
    PERFORM set_config('app.org_id', p_org::text, true);
    PERFORM set_config('app.user_groups', array_to_string(p_groups, ','), true);

    RETURN QUERY
    WITH lexical AS (
        SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.content_tsv, q) DESC, c.id) AS rnk
        FROM knowledge.chunk c, plainto_tsquery('simple', coalesce(p_query, '')) q
        WHERE c.org_id = p_org AND c.audience && p_groups
          AND c.status = 'effective' AND c.valid @> p_as_of
          AND c.content_tsv @@ q
        ORDER BY ts_rank_cd(c.content_tsv, q) DESC, c.id
        LIMIT depth
    ), dense AS (
        SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> p_dense, c.id) AS rnk
        FROM knowledge.chunk c
        WHERE c.org_id = p_org AND c.audience && p_groups
          AND c.status = 'effective' AND c.valid @> p_as_of
          AND c.embedding IS NOT NULL AND p_dense IS NOT NULL
        ORDER BY c.embedding <=> p_dense, c.id
        LIMIT depth
    ), fused AS (
        SELECT u.id, sum(1.0 / (60 + u.rnk)) AS rrf
        FROM (SELECT * FROM lexical UNION ALL SELECT * FROM dense) u
        GROUP BY u.id
    )
    SELECT c.id, c.document_version_id, c.clause_id, c.content, f.rrf::double precision
    FROM fused f JOIN knowledge.chunk c ON c.id = f.id
    ORDER BY f.rrf DESC, c.id
    LIMIT p_k;
END
$fn$;
"""


def upgrade() -> None:
    for role in ROLES:
        op.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "  # noqa: S608 - constant role names
            f"THEN CREATE ROLE {role} NOLOGIN; END IF; END $$"
        )
    op.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")

    # Lexical leg: generated tsvector ('simple' keeps Hindi, Bengali and codes intact).
    op.execute(
        "ALTER TABLE knowledge.chunk ADD COLUMN content_tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED"
    )
    op.execute(
        "COMMENT ON COLUMN knowledge.chunk.content_tsv IS "
        "'ORG: lexical index of the masked content, derived'"
    )
    op.execute("CREATE INDEX chunk_content_tsv_gin ON knowledge.chunk USING gin (content_tsv)")

    # Grants: the API has no table access, only the function (ADR 0006 point 3).
    op.execute("REVOKE ALL ON SCHEMA knowledge FROM PUBLIC")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA knowledge FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA knowledge TO utinix_worker, utinix_retrieval_owner")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA knowledge TO utinix_worker")
    op.execute("GRANT SELECT ON knowledge.chunk TO utinix_retrieval_owner")

    # RLS: forced on every knowledge table; no policy for a role means no rows for it.
    for table in KNOWLEDGE:
        op.execute(f"ALTER TABLE knowledge.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE knowledge.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_worker ON knowledge.{table} TO utinix_worker "
            f"USING ({ORG}) WITH CHECK ({ORG})"
        )
    op.execute(
        "CREATE POLICY chunk_reader ON knowledge.chunk FOR SELECT TO utinix_retrieval_owner "
        f"USING ({ORG} AND audience && {GROUPS})"
    )

    op.execute("CREATE SCHEMA retrieval")
    op.execute("COMMENT ON SCHEMA retrieval IS 'Vault: the only door to chunks; functions only'")
    op.execute(SEARCH)
    signature = "retrieval.search_chunks(uuid, text[], text, vector, timestamptz, integer)"
    op.execute(f"ALTER FUNCTION {signature} OWNER TO utinix_retrieval_owner")
    op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA retrieval TO utinix_api")
    op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO utinix_api")


def downgrade() -> None:
    op.execute("DROP SCHEMA retrieval CASCADE")
    for table in KNOWLEDGE:
        op.execute(f"DROP POLICY IF EXISTS {table}_worker ON knowledge.{table}")
        op.execute(f"ALTER TABLE knowledge.{table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE knowledge.{table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS chunk_reader ON knowledge.chunk")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA knowledge FROM utinix_worker")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA knowledge FROM utinix_retrieval_owner")
    op.execute("REVOKE ALL ON SCHEMA knowledge FROM utinix_worker, utinix_retrieval_owner")
    op.execute("ALTER TABLE knowledge.chunk DROP COLUMN content_tsv")
    # Roles are cluster-wide and may be shared by other databases: they are left in place.
