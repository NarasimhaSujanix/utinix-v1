"""knowledge metadata: sources, file details, chunk positions, admin console access

AD-KN-01/02/03/10/13/15/17 and KN-06. The API (admin console) reads collection, document,
version and job metadata for admin roles only, and never `chunk` or `clause` (ADR 0006).
The ingestion job queue follows in 0007.
"""

from __future__ import annotations

from alembic import op

revision: str = "0006_knowledge_metadata"
down_revision: str | None = "0005_storage"

DDL = r"""
ALTER TABLE knowledge.collection
    ADD COLUMN description text CHECK (length(description) <= 1000),
    ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    ADD COLUMN owner_user_id uuid,
    ADD COLUMN default_audience text[] NOT NULL DEFAULT '{}'
        CHECK (array_position(default_audience, NULL) IS NULL
               AND array_position(default_audience, '') IS NULL
               AND strpos(array_to_string(default_audience, ''), ',') = 0);
CREATE TABLE knowledge.collection_source (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    collection_id uuid NOT NULL REFERENCES knowledge.collection (id),
    kind text NOT NULL CHECK (kind IN ('upload', 'smb')),
    config jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(config) = 'object'
        AND NOT config ?| ARRAY['password', 'secret', 'token', 'private_key']),
    enabled boolean NOT NULL DEFAULT true,
    last_sync_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE knowledge.document
    ADD COLUMN source_id uuid REFERENCES knowledge.collection_source (id),
    ADD COLUMN external_ref text CHECK (length(external_ref) <= 1000);
ALTER TABLE knowledge.document_version
    ADD COLUMN sha256 text CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    ADD COLUMN page_count integer CHECK (page_count > 0),
    ADD COLUMN uploaded_by uuid,
    ADD COLUMN approved_by uuid,
    ADD COLUMN approved_at timestamptz,
    ADD CONSTRAINT version_four_eyes CHECK (approved_by IS NULL OR approved_by <> uploaded_by),
    ADD CONSTRAINT version_approval_pair CHECK ((approved_by IS NULL) = (approved_at IS NULL));
ALTER TABLE knowledge.chunk
    ADD COLUMN page_start integer CHECK (page_start > 0),
    ADD COLUMN page_end integer,
    ADD COLUMN section_path text CHECK (length(section_path) <= 500),
    ADD COLUMN bboxes jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(bboxes) = 'array'),
    ADD CONSTRAINT chunk_pages CHECK (page_end >= page_start);
"""

ORG_ID = "ORG: owning organisation; RLS key"
COMMENTS: dict[str, dict[str, str]] = {
    "collection": {
        "description": "ORG: what the collection holds",
        "status": "ORG: active or archived",
        "owner_user_id": "PER: knowledge owner responsible for the collection",
        "default_audience": "ORG: groups given to new documents (access step, AD-KN-10)",
    },
    "collection_source": {
        "id": "ORG: UUIDv7 identifier",
        "org_id": ORG_ID,
        "collection_id": "ORG: collection fed by this source",
        "kind": "ORG: upload or smb (Windows file share); more kinds in P1",
        "config": "ORG: source settings (share path, folder); secrets are refused",
        "enabled": "ORG: whether the source syncs",
        "last_sync_at": "ORG: last completed sync",
        "created_at": "ORG: row creation time",
    },
    "document": {
        "source_id": "ORG: source the document came from",
        "external_ref": "ORG: path or id of the file in its source",
    },
    "document_version": {
        "sha256": "ORG: SHA-256 of the original file",
        "page_count": "ORG: pages in the original",
        "uploaded_by": "PER: user who uploaded this version",
        "approved_by": "PER: knowledge owner who approved it; never the uploader",
        "approved_at": "AUD: approval time",
    },
    "chunk": {
        "page_start": "ORG: first page of the chunk",
        "page_end": "ORG: last page of the chunk",
        "section_path": "ORG: heading path, e.g. 'Leave > Maternity'",
        "bboxes": "ORG: quote positions per page, 0..1 from the top left (MR-14)",
    },
}

ORG = "org_id = (SELECT ops.current_org())"
ADMIN = "((SELECT ops.has_role('knowledge_owner')) OR (SELECT ops.has_role('platform_admin')))"
READER = f"({ADMIN} OR (SELECT ops.has_role('auditor')))"
META = ("collection", "collection_source", "document", "document_version")


def upgrade() -> None:
    op.execute(DDL)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN knowledge.{table}.{column} IS '{quoted}'")

    op.execute("GRANT SELECT, INSERT, UPDATE ON knowledge.collection_source TO utinix_worker")

    # Admin console: metadata only. Never chunk or clause (ADR 0006).
    op.execute("GRANT USAGE ON SCHEMA knowledge TO utinix_api")
    op.execute(f"GRANT SELECT ON {', '.join(f'knowledge.{t}' for t in META)} TO utinix_api")
    op.execute(
        "GRANT INSERT ON knowledge.collection, knowledge.collection_source, knowledge.document "
        "TO utinix_api"
    )
    op.execute(
        "GRANT UPDATE (description, status, default_audience) ON knowledge.collection TO utinix_api"
    )
    op.execute("GRANT UPDATE (enabled, config) ON knowledge.collection_source TO utinix_api")
    op.execute(
        "GRANT UPDATE (approved_by, approved_at) ON knowledge.document_version TO utinix_api"
    )

    op.execute("ALTER TABLE knowledge.collection_source ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE knowledge.collection_source FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY collection_source_worker ON knowledge.collection_source TO utinix_worker "
        f"USING ({ORG}) WITH CHECK ({ORG})"
    )
    for table in META:
        op.execute(
            f"CREATE POLICY {table}_admin_read ON knowledge.{table} FOR SELECT TO utinix_api "
            f"USING ({ORG} AND {READER})"
        )
    for table in ("collection", "collection_source", "document"):
        op.execute(
            f"CREATE POLICY {table}_admin_insert ON knowledge.{table} FOR INSERT TO utinix_api "
            f"WITH CHECK ({ORG} AND {ADMIN})"
        )
    for table in ("collection", "collection_source"):
        op.execute(
            f"CREATE POLICY {table}_admin_update ON knowledge.{table} FOR UPDATE TO utinix_api "
            f"USING ({ORG} AND {ADMIN}) WITH CHECK ({ORG})"
        )
    op.execute(
        "CREATE POLICY version_approve ON knowledge.document_version FOR UPDATE TO utinix_api "
        f"USING ({ORG} AND (SELECT ops.has_role('knowledge_owner'))) "
        f"WITH CHECK ({ORG} AND approved_by = (SELECT ops.current_user_id()))"
    )


def downgrade() -> None:
    for table in META:
        op.execute(f"REVOKE ALL ON knowledge.{table} FROM utinix_api")
    op.execute("REVOKE ALL ON SCHEMA knowledge FROM utinix_api")
    for table in META:
        op.execute(f"DROP POLICY IF EXISTS {table}_admin_read ON knowledge.{table}")
        op.execute(f"DROP POLICY IF EXISTS {table}_admin_insert ON knowledge.{table}")
        op.execute(f"DROP POLICY IF EXISTS {table}_admin_update ON knowledge.{table}")
    op.execute("DROP POLICY IF EXISTS version_approve ON knowledge.document_version")
    op.execute(
        "ALTER TABLE knowledge.chunk DROP CONSTRAINT chunk_pages, DROP COLUMN page_start, "
        "DROP COLUMN page_end, DROP COLUMN section_path, DROP COLUMN bboxes"
    )
    op.execute(
        "ALTER TABLE knowledge.document_version DROP CONSTRAINT version_four_eyes, "
        "DROP CONSTRAINT version_approval_pair, DROP COLUMN sha256, DROP COLUMN page_count, "
        "DROP COLUMN uploaded_by, DROP COLUMN approved_by, DROP COLUMN approved_at"
    )
    op.execute("ALTER TABLE knowledge.document DROP COLUMN source_id, DROP COLUMN external_ref")
    op.execute("DROP TABLE knowledge.collection_source")
    op.execute(
        "ALTER TABLE knowledge.collection DROP COLUMN description, DROP COLUMN status, "
        "DROP COLUMN owner_user_id, DROP COLUMN default_audience"
    )
