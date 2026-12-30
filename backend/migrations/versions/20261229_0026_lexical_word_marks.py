"""Lexical search splits words at every scheduled language's marks, in any locale (ADR 0034, #612)

The lexical leg indexes `to_tsvector('simple', content)`. Postgres's word parser decides what is a
letter from the database's LC_CTYPE. With `en_US.UTF-8` (the test image) every scheduled language
splits correctly, the danda and the Urdu full stop included. With the `C` locale, which a cluster
created by CloudNativePG gets by default, every non-ASCII character counts as a letter: the danda
(U+0964), the Urdu full stop (U+06D4), Ol Chiki and Meetei Mayek full stops, a no-break space, a
dash or a curly quote then glue the words on both sides into one token, and a search for one of
them finds nothing.

`knowledge.lexical_text()` turns those marks into spaces with code-point ranges, which do not
depend on the locale. The chunk's generated `content_tsv` and the query in
`retrieval.search_chunks()` both go through it, so the two sides always split the same way.
ZWNJ and ZWJ (U+200C, U+200D) are kept: they sit inside Indic and Urdu words.

`content_tsv` is dropped and added again with the new expression, which rewrites the table and
rebuilds its GIN index once. The function keeps its signature and result columns, so `CREATE OR
REPLACE` is enough; owner and grants are unchanged.

Revision number: chains from `0024_artifact` (#546), the head on `main`; 0025 is taken by
#251.
"""

from __future__ import annotations

from alembic import op

revision: str = "0026_lexical_word_marks"
down_revision: str | None = "0024_artifact"

# Sentence marks of the scheduled languages, plus the spaces and punctuation of the General
# Punctuation block (without ZWNJ/ZWJ), as code-point ranges so the locale cannot change them.
WORD_MARKS = (
    "[\\u00A0\\u060C\\u061B\\u061F\\u066A-\\u066D\\u06D4\\u0964\\u0965\\u0970"
    "\\u1C7E\\u1C7F\\uAAF0\\uAAF1\\uABEB\\u2000-\\u200B\\u200E-\\u206F\\u3000\\uFEFF]"
)

LEXICAL_TEXT = f"""
CREATE FUNCTION knowledge.lexical_text(p_content text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
RETURN regexp_replace(p_content, '{WORD_MARKS}', ' ', 'g')
"""

_HEAD = """
CREATE OR REPLACE FUNCTION retrieval.search_chunks(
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
OLD_COMMENT = "ORG: lexical index of the masked content, derived"
NEW_COMMENT = "ORG: lexical index of the masked content, derived; marks split words"
NEW_QUERY = "plainto_tsquery('simple', knowledge.lexical_text(coalesce(p_query, ''))) q"
OLD_QUERY = "plainto_tsquery('simple', coalesce(p_query, '')) q"
COLS = ",\n    page_start integer, page_end integer, breadcrumb text[]"
SELECT = ", c.page_start, c.page_end, c.breadcrumb"


def _search(query: str) -> str:
    return _HEAD.format(cols=COLS) + _BODY.format(select=SELECT).replace(OLD_QUERY, query)


def _content_tsv(expression: str, comment: str) -> None:
    op.execute("ALTER TABLE knowledge.chunk DROP COLUMN content_tsv")
    op.execute(
        "ALTER TABLE knowledge.chunk ADD COLUMN content_tsv tsvector "
        f"GENERATED ALWAYS AS (to_tsvector('simple', {expression})) STORED"
    )
    op.execute(f"COMMENT ON COLUMN knowledge.chunk.content_tsv IS '{comment}'")
    op.execute("CREATE INDEX chunk_content_tsv_gin ON knowledge.chunk USING gin (content_tsv)")


def upgrade() -> None:
    op.execute(LEXICAL_TEXT)
    op.execute("GRANT EXECUTE ON FUNCTION knowledge.lexical_text(text) TO PUBLIC")
    _content_tsv("knowledge.lexical_text(content)", NEW_COMMENT)
    op.execute(_search(NEW_QUERY))


def downgrade() -> None:
    op.execute(_search(OLD_QUERY))
    _content_tsv("content", OLD_COMMENT)
    op.execute("DROP FUNCTION knowledge.lexical_text(text)")
