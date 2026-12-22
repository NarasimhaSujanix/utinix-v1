"""Page and breadcrumb on each chunk, returned by `retrieval.search_chunks()` (KN-06, #132)

A citation must say which page a quote came from, and under which headings. Lens now knows both
for every chunk, so Vault stores them:

- `knowledge.chunk.page_start` and `page_end` (added by 0006, unused until now): the 1-based
  source pages the chunk spans; NULL for formats without pages (Markdown, plain text). 0006's
  `chunk_pages` check already keeps `page_end >= page_start`. A Lens chunk never crosses a page,
  so both hold the same page.
- `knowledge.chunk.breadcrumb`: the heading path from the document root. Lens masks it before it
  reaches Vault (I-6), the same as `content`.

0006's `section_path` is dropped: nothing reads or writes it, and `breadcrumb` supersedes it.
Neither change alters who can see a chunk: the table's RLS and `search_chunks()`'s audience,
status and validity filters are untouched. The function gains two result columns, which Postgres
cannot do with `CREATE OR REPLACE`, so it is dropped and re-created exactly as in 0002 with its
owner and grants re-applied.

Revision number: `0019_chat_attachment` is claimed by an open branch (ADR 0023), so this takes
0020 and chains from the current head, `0019_weave_events`. Whichever lands second re-points
its `down_revision`.
"""

from __future__ import annotations

from alembic import op

revision: str = "0020_chunk_page_breadcrumb"
down_revision: str | None = "0019_weave_events"

SIGNATURE = "retrieval.search_chunks(uuid, text[], text, vector, timestamptz, integer)"

# The body is the one in 0002; `NEW_*` adds the two columns, `OLD_*` is 0002's text.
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
    SELECT c.id, c.document_version_id, c.clause_id, c.content, f.rrf::double precision{select}
    FROM fused f JOIN knowledge.chunk c ON c.id = f.id
    ORDER BY f.rrf DESC, c.id
    LIMIT p_k;
END
$fn$;
"""
NEW_SEARCH = _HEAD.format(
    cols=",\n    page_start integer, page_end integer, breadcrumb text[]"
) + _BODY.format(select=", c.page_start, c.page_end, c.breadcrumb")
OLD_SEARCH = _HEAD.format(cols="") + _BODY.format(select="")


def _recreate(sql: str) -> None:
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    op.execute(sql)
    op.execute(f"ALTER FUNCTION {SIGNATURE} OWNER TO utinix_retrieval_owner")
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO utinix_api")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE knowledge.chunk "
        "ADD COLUMN breadcrumb text[] NOT NULL DEFAULT '{}' "
        "CONSTRAINT chunk_breadcrumb_shape CHECK (array_position(breadcrumb, NULL) IS NULL "
        "AND cardinality(breadcrumb) <= 16 "
        "AND length(array_to_string(breadcrumb, '')) <= 500), "
        "DROP COLUMN section_path"
    )
    op.execute(
        "COMMENT ON COLUMN knowledge.chunk.breadcrumb IS "
        "'ORG: heading path from the document root, masked at ingress (I-6)'"
    )
    _recreate(NEW_SEARCH)


def downgrade() -> None:
    _recreate(OLD_SEARCH)
    op.execute(
        "ALTER TABLE knowledge.chunk DROP COLUMN breadcrumb, "
        "ADD COLUMN section_path text CHECK (length(section_path) <= 500)"
    )
    op.execute(
        "COMMENT ON COLUMN knowledge.chunk.section_path IS "
        "'ORG: heading path, e.g. ''Leave > Maternity'''"
    )
