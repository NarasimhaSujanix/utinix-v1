"""Each search result says which document it is from: `document_id` and `title` (#134 follow-up)

`retrieval.search_chunks()` returned chunks with their version id only. Ordinary staff may not read
`knowledge.document`, so the API could not name the source of a quote, and the answer path dropped
every chunk it could not title (fail closed). In dev a hand-written manifest stood in; anywhere
else no knowledge chunk could ever be cited.

The function now joins each returned chunk to its version and document and returns the
document's id and title with it. It is the same function otherwise: the audience, status and
validity filters run before fusion exactly as in 0021, and a title is returned only for a chunk
the caller may already see. Titles are ORG data ("may name internal units, never a person").

The function's owner, `utinix_retrieval_owner`, gains SELECT on two columns of
`knowledge.document_version` (id, document_id) and two of `knowledge.document` (id, title), each
behind a policy scoped to the organisation the function sets. Nothing else changes for any role.

Revision number: kept as 0029, chained after `0034_collection_settings` (#713), the head on `main`.
"""

from __future__ import annotations

from alembic import op

revision: str = "0029_search_titles"
down_revision: str | None = "0034_collection_settings"

SIGNATURE = "retrieval.search_chunks(uuid, text[], text, vector, timestamptz, integer)"
OWNER = "utinix_retrieval_owner"

# 0021's text with 0026's query through `knowledge.lexical_text()` (#612); `{cols}` and
# `{select}` extend it.
_HEAD = """
CREATE FUNCTION retrieval.search_chunks(
    p_org uuid, p_groups text[], p_query text, p_dense vector(1024), p_as_of timestamptz,
    p_k integer DEFAULT 20
) RETURNS TABLE (
    chunk_id uuid, document_version_id uuid, clause_id uuid, content text,
    score double precision{cols}
)
"""
_BODY = """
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
        FROM knowledge.chunk c,
             plainto_tsquery('simple', knowledge.lexical_text(coalesce(p_query, ''))) q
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
    SELECT c.id, c.document_version_id, c.clause_id, c.content, f.rrf::double precision{select}
    FROM fused f JOIN knowledge.chunk c ON c.id = f.id
    ORDER BY f.rrf DESC, c.id
    LIMIT p_k;
END
$fn$;
"""
_PAGES_COLS = ",\n    page_start integer, page_end integer, breadcrumb text[]"
_PAGES_SELECT = ", c.page_start, c.page_end, c.breadcrumb"
NEW_SEARCH = _HEAD.format(cols=_PAGES_COLS + ",\n    document_id uuid, title text") + _BODY.format(
    select=_PAGES_SELECT + ", d.id, d.title"
).replace(
    "FROM fused f JOIN knowledge.chunk c ON c.id = f.id",
    "FROM fused f JOIN knowledge.chunk c ON c.id = f.id\n"
    "    JOIN knowledge.document_version v ON v.id = c.document_version_id\n"
    "    JOIN knowledge.document d ON d.id = v.document_id",
)
OLD_SEARCH = _HEAD.format(cols=_PAGES_COLS) + _BODY.format(select=_PAGES_SELECT)

ORG_ONLY = "org_id = NULLIF(current_setting('app.org_id', true), '')::uuid"


def _recreate(sql: str) -> None:
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    op.execute(sql)
    op.execute(f"ALTER FUNCTION {SIGNATURE} OWNER TO {OWNER}")
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO utinix_api")


def upgrade() -> None:
    op.execute(f"GRANT SELECT (id, document_id, org_id) ON knowledge.document_version TO {OWNER}")
    op.execute(f"GRANT SELECT (id, title, org_id) ON knowledge.document TO {OWNER}")
    op.execute(
        f"CREATE POLICY document_version_title_reader ON knowledge.document_version "
        f"FOR SELECT TO {OWNER} USING ({ORG_ONLY})"
    )
    op.execute(
        f"CREATE POLICY document_title_reader ON knowledge.document "
        f"FOR SELECT TO {OWNER} USING ({ORG_ONLY})"
    )
    _recreate(NEW_SEARCH)


def downgrade() -> None:
    _recreate(OLD_SEARCH)
    op.execute("DROP POLICY document_title_reader ON knowledge.document")
    op.execute("DROP POLICY document_version_title_reader ON knowledge.document_version")
    op.execute(f"REVOKE SELECT (id, title, org_id) ON knowledge.document FROM {OWNER}")  # noqa: S608 - constant role name
    op.execute(
        f"REVOKE SELECT (id, document_id, org_id) ON knowledge.document_version FROM {OWNER}"  # noqa: S608 - constant role name
    )
