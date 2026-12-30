"""conversation.artifact + conversation.artifact_version: Document and Code (ADR 0029 step 2b)

Vault's index for the artifacts flag. One row of ``conversation.artifact`` per artifact, one
row of ``conversation.artifact_version`` per saved version, body included. Bodies are
model-written, masked text of at most 64 KiB, kept in Postgres like chat message text (ADR 0029
as amended on #169): no object store, so no quarantine wait for text Utinix wrote itself.

RLS: the owner only (I-5); identity from the verified session (I-2). Masking is the caller's
job: both ``title`` and the body MaskedText are already masked when they arrive (I-6). Every
read filters soft-deleted rows, so a deleted artifact behaves as missing.

See ADR 0029 (`docs/adr/0029-artifacts-behind-a-capability-flag.md`) for the decision.
"""

from __future__ import annotations

from alembic import op

revision: str = "0024_artifact"
down_revision: str | None = "0023_gateway_request_message_id"
branch_labels: str | None = None
depends_on: str | None = None

# Mirrors utinix.vault.ports.MAX_ARTIFACT_VERSION_BYTES. Changing this needs the port cap too.
MAX_ARTIFACT_VERSION_BYTES = 64 * 1024


TABLE_ARTIFACT = f"""
CREATE TABLE conversation.artifact (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    chat_id uuid NOT NULL REFERENCES conversation.chat (id) ON DELETE CASCADE,
    message_id uuid NOT NULL,
    type text NOT NULL CHECK (type IN ('Document', 'Code')),
    title text NOT NULL CHECK (length(title) <= 200),
    current_version integer NOT NULL DEFAULT 1 CHECK (current_version >= 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz
);
-- list_mine pages by id (UUIDv7, so time-ordered) under the owner's RLS: index what it reads.
CREATE INDEX artifact_mine ON conversation.artifact (user_id, id DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX artifact_by_chat ON conversation.artifact (chat_id, created_at)
    WHERE deleted_at IS NULL;
CREATE TRIGGER artifact_updated_at BEFORE UPDATE ON conversation.artifact
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();

CREATE TABLE conversation.artifact_version (
    artifact_id uuid NOT NULL REFERENCES conversation.artifact (id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version >= 1),
    body text NOT NULL,
    size_bytes integer NOT NULL
        CHECK (size_bytes = octet_length(body)
               AND size_bytes BETWEEN 1 AND {MAX_ARTIFACT_VERSION_BYTES}),
    citations jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid NOT NULL,
    PRIMARY KEY (artifact_id, version)  -- also serves ``ORDER BY version DESC`` (backward scan)
);
"""

GRANTS = """
GRANT SELECT, INSERT, UPDATE (current_version, updated_at, deleted_at)
    ON conversation.artifact TO utinix_api;
GRANT SELECT, INSERT ON conversation.artifact_version TO utinix_api;

ALTER TABLE conversation.artifact ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation.artifact FORCE ROW LEVEL SECURITY;
ALTER TABLE conversation.artifact_version ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation.artifact_version FORCE ROW LEVEL SECURITY;
"""

OWN_ARTIFACT = "org_id = (SELECT ops.current_org()) AND user_id = (SELECT ops.current_user_id())"

# artifact_version carries no org/user of its own; RLS reads up through the parent row.
OWN_VERSION = (
    "artifact_id IN (SELECT a.id FROM conversation.artifact a "
    "WHERE a.org_id = (SELECT ops.current_org()) "
    "AND a.user_id = (SELECT ops.current_user_id()) "
    "AND a.deleted_at IS NULL)"
)

POLICIES = f"""
CREATE POLICY artifact_own ON conversation.artifact TO utinix_api
    USING ({OWN_ARTIFACT})
    WITH CHECK ({OWN_ARTIFACT});

CREATE POLICY artifact_version_own ON conversation.artifact_version TO utinix_api
    USING ({OWN_VERSION})
    WITH CHECK ({OWN_VERSION});
"""


COMMENTS: dict[tuple[str, str], str] = {
    ("artifact", "id"): "ORG: UUIDv7 identifier",
    ("artifact", "org_id"): "ORG: owning organisation; RLS key",
    ("artifact", "user_id"): "PER: author; RLS key (I-5)",
    ("artifact", "chat_id"): "PER: the chat this artifact grew out of",
    ("artifact", "message_id"): "PER: the assistant message that emitted it",
    ("artifact", "type"): "ORG: Document | Code (ADR 0029 step 2)",
    ("artifact", "title"): "PER: display name, masked at verify-time (I-6)",
    ("artifact", "current_version"): "ORG: highest version in artifact_version",
    ("artifact", "created_at"): "PER: first-version time",
    ("artifact", "updated_at"): "ORG: last metadata change",
    ("artifact", "deleted_at"): "PER: soft-delete; tombstone, does not cascade to versions",
    ("artifact_version", "artifact_id"): "ORG: parent row",
    ("artifact_version", "version"): "ORG: 1-based, monotonic",
    ("artifact_version", "body"): "PER: masked body (I-6); never logged (I-1)",
    ("artifact_version", "size_bytes"): "ORG: body size, capped at MAX_ARTIFACT_VERSION_BYTES",
    ("artifact_version", "citations"): (
        "PER: [{chunk_id, document_version_id, title, quote}]; quotes masked (I-6)"
    ),
    ("artifact_version", "created_at"): "PER: version time",
    ("artifact_version", "created_by"): "PER: Keystone user_id (I-1: logs use HMAC, not this)",
}


def upgrade() -> None:
    op.execute(TABLE_ARTIFACT)
    op.execute(GRANTS)
    op.execute(POLICIES)
    for (table, column), comment in COMMENTS.items():
        quoted = comment.replace("'", "''")
        op.execute(f"COMMENT ON COLUMN conversation.{table}.{column} IS '{quoted}'")


def downgrade() -> None:
    op.execute("DROP TABLE conversation.artifact_version; DROP TABLE conversation.artifact;")
