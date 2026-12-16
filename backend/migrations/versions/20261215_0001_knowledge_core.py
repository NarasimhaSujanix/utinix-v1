"""knowledge core: collection, document, document_version, clause, chunk

ADR 0006 and ADR 0013. The retrieval function, roles, grants, RLS and BM25 (pg_textsearch)
indexes come in the next migration, once the CNPG image with the extension is pinned.
"""

from __future__ import annotations

from alembic import op

revision: str = "0001_knowledge_core"
down_revision: str | None = None

EMBEDDING_DIM = 1024  # bge-m3 and Qwen3-Embedding-0.6B both emit 1024 (ADR 0005).

STATUS = "status text NOT NULL CHECK (status IN ('draft', 'effective', 'superseded', 'withdrawn'))"
VALID = "valid tstzrange NOT NULL CHECK (NOT isempty(valid))"

TABLES = f"""
CREATE TABLE knowledge.collection (
    id uuid PRIMARY KEY,
    org_id uuid NOT NULL,
    name text NOT NULL,
    privacy_class text NOT NULL CHECK (privacy_class IN ('PUB', 'ORG', 'PER', 'CPI', 'RST')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, name)
);
CREATE TABLE knowledge.document (
    id uuid PRIMARY KEY,
    org_id uuid NOT NULL,
    collection_id uuid NOT NULL REFERENCES knowledge.collection (id),
    title text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE knowledge.document_version (
    id uuid PRIMARY KEY,
    org_id uuid NOT NULL,
    document_id uuid NOT NULL REFERENCES knowledge.document (id),
    version_no integer NOT NULL CHECK (version_no > 0),
    {STATUS},
    {VALID},
    source_object_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, version_no)
);
CREATE TABLE knowledge.clause (
    id uuid PRIMARY KEY,
    org_id uuid NOT NULL,
    document_id uuid NOT NULL REFERENCES knowledge.document (id),
    document_version_id uuid NOT NULL REFERENCES knowledge.document_version (id),
    clause_key text NOT NULL,
    {STATUS},
    {VALID},
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT clause_one_effective_version EXCLUDE USING gist (
        document_id WITH =, clause_key WITH =, valid WITH &&
    ) WHERE (status = 'effective')
);
CREATE TABLE knowledge.chunk (
    id uuid PRIMARY KEY,
    org_id uuid NOT NULL,
    document_version_id uuid NOT NULL REFERENCES knowledge.document_version (id),
    clause_id uuid REFERENCES knowledge.clause (id),
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    audience text[] NOT NULL CHECK (cardinality(audience) > 0),
    {STATUS},
    {VALID},
    content text NOT NULL,
    embedding vector({EMBEDDING_DIM}),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_version_id, ordinal)
);
CREATE INDEX chunk_audience_gin ON knowledge.chunk USING gin (audience);
CREATE INDEX chunk_valid_gist ON knowledge.chunk USING gist (valid);
CREATE INDEX chunk_embedding_hnsw ON knowledge.chunk USING hnsw (embedding vector_cosine_ops);
CREATE INDEX clause_document_version ON knowledge.clause (document_version_id);
"""

_STATUS = "ORG: lifecycle; only 'effective' rows are retrievable"
_VALID = "ORG: period in force; retrieval requires valid @> as_of"
_COMMON = {
    "id": "ORG: UUIDv7 identifier",
    "org_id": "ORG: owning organisation; RLS key",
    "created_at": "ORG: row creation time",
}
COMMENTS: dict[str, dict[str, str]] = {
    "collection": {
        "name": "ORG: collection name shown to admins",
        "privacy_class": "ORG: highest privacy class of documents in this collection",
    },
    "document": {
        "collection_id": "ORG: parent collection",
        "title": "ORG: document title; may name internal units, never a person",
    },
    "document_version": {
        "document_id": "ORG: parent document",
        "version_no": "ORG: 1-based version number",
        "status": _STATUS,
        "valid": _VALID,
        "source_object_id": "ORG: storage.stored_object holding the original file (ADR 0014)",
    },
    "clause": {
        "document_id": "ORG: document lineage the clause belongs to",
        "document_version_id": "ORG: version that introduced this clause text",
        "clause_key": "ORG: stable clause reference, e.g. 'HR-LEAVE 4.2'",
        "status": _STATUS,
        "valid": _VALID,
    },
    "chunk": {
        "document_version_id": "ORG: version this chunk was cut from",
        "clause_id": "ORG: clause this chunk belongs to, if any",
        "ordinal": "ORG: position within the version",
        "audience": "ORG: groups allowed to retrieve this chunk (ADR 0006)",
        "status": _STATUS + "; copied from the clause or version",
        "valid": _VALID + "; copied from the clause or version",
        "content": "ORG: chunk text, masked at ingress (I-6); see collection.privacy_class",
        "embedding": f"ORG: dense vector, {EMBEDDING_DIM} dimensions",
    },
}


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("CREATE SCHEMA knowledge")
    op.execute("COMMENT ON SCHEMA knowledge IS 'Vault: documents, versions, clauses, chunks'")
    op.execute(TABLES)
    for table, columns in COMMENTS.items():
        for column, comment in (_COMMON | columns).items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN knowledge.{table}.{column} IS '{quoted}'")


def downgrade() -> None:
    op.execute("DROP SCHEMA knowledge CASCADE")
