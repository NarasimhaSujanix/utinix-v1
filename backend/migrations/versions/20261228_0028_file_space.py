"""Personal file space: `storage.file_entry`, `storage.file_share`, `storage.file_quota`

Every user has their own tree of folders and files (`file_entry`). The bytes are a
`stored_object` owned by `user_space`/<user id>, so they are scanned, deduplicated per user and
released like every other upload (ADR 0014). Names are masked at ingress (I-6).

**Who sees what (RLS).** `storage.file_access(entry)` answers `owner`, `edit`, `view` or NULL
for the calling session. The owner always sees their entries, trashed ones included. Anyone else
needs a share on the entry or on a folder above it, for their user id or one of the groups in
their session, and nothing above it may be in the trash. Admin roles get no extra reach into
someone's files: admins see only per-user totals (`storage.file_usage`), never names.

**Who changes what.** The owner does everything. An `edit` grantee may add files and folders
inside a shared folder (owned by the folder's owner) and rename entries there; moving, trashing
and sharing stay with the owner. The retention sweep (`utinix_worker`) purges the trash.

`file_access` runs as `utinix_files_guard`, which sees every row of these two tables, so the
policy can follow shares up the tree without calling itself.
"""

from __future__ import annotations

from alembic import op

revision: str = "0028_file_space"
down_revision: str | None = "0027_chat_file_chunks"
branch_labels: str | None = None
depends_on: str | None = None

GUARD = "utinix_files_guard"
OPS_FUNCTIONS = (
    "ops.current_org(), ops.current_user_id(), ops.current_groups(), ops.current_roles(), "
    "ops.has_role(text)"
)
ORG = "org_id = (SELECT ops.current_org())"
DEFAULT_LIMIT = 5 * 1024**3  # vault.ports.DEFAULT_QUOTA_BYTES
ME = "(SELECT ops.current_user_id())"
NAME = r"length(name) BETWEEN 1 AND 255 AND name !~ '[/\\\x00-\x1f]' AND name NOT IN ('.', '..')"
# As 0020_chat_attachment left it; this migration only adds 'user_space'.
OWNER_KINDS_OLD = (
    "'document_version', 'message', 'project', 'artifact', 'test_set', 'export', 'chat_attachment'"
)

UPGRADE = f"""
ALTER TABLE storage.stored_object DROP CONSTRAINT stored_object_owner_kind_check;
ALTER TABLE storage.stored_object ADD CONSTRAINT stored_object_owner_kind_check
    CHECK (owner_kind IN ({OWNER_KINDS_OLD}, 'user_space'));

CREATE TABLE storage.file_entry (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    parent_id uuid,
    kind text NOT NULL CHECK (kind IN ('folder', 'file')),
    name text NOT NULL CHECK ({NAME}),
    object_id uuid REFERENCES storage.stored_object (id),
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    trashed_at timestamptz,
    UNIQUE (org_id, owner_id, id),
    FOREIGN KEY (org_id, owner_id, parent_id)
        REFERENCES storage.file_entry (org_id, owner_id, id) ON DELETE CASCADE,
    CHECK ((kind = 'file') = (object_id IS NOT NULL)),
    CHECK (parent_id IS DISTINCT FROM id)
);
-- One live name per folder, case-insensitive (Windows and macOS users share files).
CREATE UNIQUE INDEX file_entry_name ON storage.file_entry
    (org_id, owner_id, coalesce(parent_id, '00000000-0000-0000-0000-000000000000'), lower(name))
    WHERE trashed_at IS NULL;
CREATE INDEX file_entry_parent ON storage.file_entry (parent_id);
CREATE INDEX file_entry_object ON storage.file_entry (object_id);
CREATE INDEX file_entry_trash ON storage.file_entry (org_id, trashed_at)
    WHERE trashed_at IS NOT NULL;
-- A file's listing says whether Lens is reading it into one of the caller's chats.
CREATE INDEX attachment_object ON conversation.attachment (object_id) WHERE deleted_at IS NULL;

CREATE TABLE storage.file_share (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    entry_id uuid NOT NULL REFERENCES storage.file_entry (id) ON DELETE CASCADE,
    grantee_user uuid,
    grantee_group text CHECK (length(grantee_group) BETWEEN 1 AND 200
                              AND grantee_group NOT LIKE '%,%'),
    access text NOT NULL CHECK (access IN ('view', 'edit')),
    granted_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((grantee_user IS NULL) <> (grantee_group IS NULL))
);
CREATE UNIQUE INDEX file_share_user ON storage.file_share (entry_id, grantee_user)
    WHERE grantee_user IS NOT NULL;
CREATE UNIQUE INDEX file_share_group ON storage.file_share (entry_id, grantee_group)
    WHERE grantee_group IS NOT NULL;
CREATE INDEX file_share_to_user ON storage.file_share (org_id, grantee_user);
CREATE INDEX file_share_to_group ON storage.file_share (org_id, grantee_group);

CREATE TABLE storage.file_quota (
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    bytes_limit bigint NOT NULL CHECK (bytes_limit >= 0),
    set_by uuid NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id)
);

-- What the calling session may do with one entry: owner, edit, view, or NULL (nothing).
CREATE FUNCTION storage.file_access(p_entry uuid) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    WITH RECURSIVE up (id, parent_id, owner_id, org_id, trashed, depth) AS (
        SELECT e.id, e.parent_id, e.owner_id, e.org_id, e.trashed_at IS NOT NULL, 0
        FROM storage.file_entry e WHERE e.id = p_entry
        UNION ALL
        SELECT p.id, p.parent_id, p.owner_id, p.org_id, p.trashed_at IS NOT NULL, up.depth + 1
        FROM storage.file_entry p JOIN up ON p.id = up.parent_id
        WHERE up.depth < 64
    ), self AS (SELECT org_id, owner_id FROM up WHERE depth = 0)
    SELECT CASE
        WHEN NOT EXISTS (SELECT 1 FROM self WHERE org_id = ops.current_org()) THEN NULL
        WHEN EXISTS (SELECT 1 FROM self WHERE owner_id = ops.current_user_id()) THEN 'owner'
        WHEN EXISTS (SELECT 1 FROM up WHERE trashed) THEN NULL
        ELSE (SELECT CASE WHEN bool_or(s.access = 'edit') THEN 'edit'
                          WHEN count(*) > 0 THEN 'view' END
              FROM storage.file_share s JOIN up ON s.entry_id = up.id
              WHERE s.org_id = ops.current_org()
                AND (s.grantee_user = ops.current_user_id()
                     OR s.grantee_group = ANY (ops.current_groups())))
    END
$$;

-- Edit grantees may only rename; identity, ownership and placement never change in place
-- except by the owner (moving and trashing).
CREATE FUNCTION storage.guard_file_entry() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.id, NEW.org_id, NEW.owner_id, NEW.kind, NEW.object_id, NEW.created_by,
        NEW.created_at) IS DISTINCT FROM
       (OLD.id, OLD.org_id, OLD.owner_id, OLD.kind, OLD.object_id, OLD.created_by,
        OLD.created_at) THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'a file entry''s identity, owner and content are immutable';
    END IF;
    IF (NEW.parent_id, NEW.trashed_at) IS DISTINCT FROM (OLD.parent_id, OLD.trashed_at)
       AND OLD.owner_id IS DISTINCT FROM ops.current_user_id() THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'only the owner moves or trashes an entry';
    END IF;
    -- A folder never moves into itself or below itself.
    IF NEW.parent_id IS DISTINCT FROM OLD.parent_id AND NEW.parent_id IS NOT NULL AND EXISTS (
        WITH RECURSIVE up (id, parent_id, depth) AS (
            SELECT e.id, e.parent_id, 0 FROM storage.file_entry e WHERE e.id = NEW.parent_id
            UNION ALL
            SELECT p.id, p.parent_id, up.depth + 1
            FROM storage.file_entry p JOIN up ON p.id = up.parent_id WHERE up.depth < 64)
        SELECT 1 FROM up WHERE up.id = NEW.id) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'a folder cannot move into itself';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER file_entry_guard BEFORE UPDATE ON storage.file_entry
    FOR EACH ROW EXECUTE FUNCTION storage.guard_file_entry();
CREATE TRIGGER file_entry_updated_at BEFORE UPDATE ON storage.file_entry
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
CREATE TRIGGER file_quota_updated_at BEFORE UPDATE ON storage.file_quota
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();

-- Per-user totals for platform admins and auditors: counts and bytes, never names.
CREATE FUNCTION storage.file_usage()
RETURNS TABLE (user_id uuid, files bigint, bytes numeric, trashed_bytes numeric,
               bytes_limit bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT e.owner_id, count(*) FILTER (WHERE e.kind = 'file'),
           coalesce(sum(o.size_bytes) FILTER (WHERE e.trashed_at IS NULL), 0),
           coalesce(sum(o.size_bytes) FILTER (WHERE e.trashed_at IS NOT NULL), 0),
           coalesce(q.bytes_limit, {DEFAULT_LIMIT})
    FROM storage.file_entry e
    LEFT JOIN storage.stored_object o ON o.id = e.object_id
    LEFT JOIN storage.file_quota q ON q.org_id = e.org_id AND q.user_id = e.owner_id
    WHERE e.org_id = ops.current_org()
      AND (ops.has_role('platform_admin') OR ops.has_role('auditor'))
    GROUP BY e.owner_id, q.bytes_limit
$$;

-- One space's totals: for its owner, or for someone who may add files to it (edit share).
CREATE FUNCTION storage.space_usage(p_owner uuid)
RETURNS TABLE (files bigint, bytes numeric, trashed_bytes numeric, bytes_limit bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT count(e.id) FILTER (WHERE e.kind = 'file'),
           coalesce(sum(o.size_bytes) FILTER (WHERE e.trashed_at IS NULL), 0),
           coalesce(sum(o.size_bytes) FILTER (WHERE e.trashed_at IS NOT NULL), 0),
           coalesce((SELECT q.bytes_limit FROM storage.file_quota q
                     WHERE q.org_id = ops.current_org() AND q.user_id = p_owner), {DEFAULT_LIMIT})
    FROM storage.file_entry e
    LEFT JOIN storage.stored_object o ON o.id = e.object_id
    WHERE e.org_id = ops.current_org() AND e.owner_id = p_owner
      AND (p_owner = ops.current_user_id() OR EXISTS (
          SELECT 1 FROM storage.file_share s JOIN storage.file_entry f ON f.id = s.entry_id
          WHERE f.org_id = ops.current_org() AND f.owner_id = p_owner AND s.access = 'edit'
            AND (s.grantee_user = ops.current_user_id()
                 OR s.grantee_group = ANY (ops.current_groups()))))
$$;

ALTER TABLE storage.file_entry ENABLE ROW LEVEL SECURITY;
ALTER TABLE storage.file_entry FORCE ROW LEVEL SECURITY;
ALTER TABLE storage.file_share ENABLE ROW LEVEL SECURITY;
ALTER TABLE storage.file_share FORCE ROW LEVEL SECURITY;
ALTER TABLE storage.file_quota ENABLE ROW LEVEL SECURITY;
ALTER TABLE storage.file_quota FORCE ROW LEVEL SECURITY;

GRANT SELECT, INSERT ON storage.file_entry TO utinix_api;
GRANT UPDATE (name, parent_id, trashed_at) ON storage.file_entry TO utinix_api;
GRANT SELECT, DELETE ON storage.file_entry TO utinix_worker;
-- Columns first: a row being inserted is not yet visible to file_access (RETURNING).
CREATE POLICY file_read ON storage.file_entry FOR SELECT TO utinix_api
    USING ({ORG} AND (owner_id = {ME} OR (trashed_at IS NULL AND (
        storage.file_access(id) IS NOT NULL
        OR (parent_id IS NOT NULL AND storage.file_access(parent_id) IS NOT NULL)))));
CREATE POLICY file_add ON storage.file_entry FOR INSERT TO utinix_api
    WITH CHECK ({ORG} AND created_by = {ME} AND trashed_at IS NULL AND (
        (owner_id = {ME} AND (parent_id IS NULL
                              OR storage.file_access(parent_id) = 'owner'))
        OR (parent_id IS NOT NULL AND storage.file_access(parent_id) = 'edit')));
CREATE POLICY file_change ON storage.file_entry FOR UPDATE TO utinix_api
    USING ({ORG} AND storage.file_access(id) IN ('owner', 'edit'))
    WITH CHECK ({ORG});  -- the guard keeps placement with the owner; the FK keeps one owner
CREATE POLICY file_purge ON storage.file_entry FOR ALL TO utinix_worker
    USING ({ORG}) WITH CHECK ({ORG});

GRANT SELECT, INSERT, DELETE ON storage.file_share TO utinix_api;
CREATE POLICY share_read ON storage.file_share FOR SELECT TO utinix_api
    USING ({ORG} AND (grantee_user = {ME}
                      OR grantee_group = ANY (ops.current_groups())
                      OR storage.file_access(entry_id) = 'owner'));
CREATE POLICY share_add ON storage.file_share FOR INSERT TO utinix_api
    WITH CHECK ({ORG} AND granted_by = {ME} AND storage.file_access(entry_id) = 'owner'
                AND grantee_user IS DISTINCT FROM {ME});
CREATE POLICY share_remove ON storage.file_share FOR DELETE TO utinix_api
    USING ({ORG} AND storage.file_access(entry_id) = 'owner');

GRANT SELECT, INSERT, UPDATE (bytes_limit, set_by) ON storage.file_quota TO utinix_api;
CREATE POLICY quota_read ON storage.file_quota FOR SELECT TO utinix_api
    USING ({ORG} AND (user_id = {ME} OR (SELECT ops.has_role('platform_admin'))
                      OR (SELECT ops.has_role('auditor'))));
CREATE POLICY quota_set ON storage.file_quota FOR INSERT TO utinix_api
    WITH CHECK ({ORG} AND set_by = {ME} AND (SELECT ops.has_role('platform_admin')));
CREATE POLICY quota_change ON storage.file_quota FOR UPDATE TO utinix_api
    USING ({ORG} AND (SELECT ops.has_role('platform_admin')))
    WITH CHECK ({ORG} AND set_by = {ME});

GRANT USAGE ON SCHEMA storage TO {GUARD};
GRANT SELECT ON storage.file_entry, storage.file_share TO {GUARD};
GRANT SELECT ON storage.stored_object, storage.file_quota TO {GUARD};
CREATE POLICY file_guard ON storage.file_entry FOR SELECT TO {GUARD} USING (true);
CREATE POLICY share_guard ON storage.file_share FOR SELECT TO {GUARD} USING (true);
CREATE POLICY quota_guard ON storage.file_quota FOR SELECT TO {GUARD} USING (true);
CREATE POLICY object_files_guard ON storage.stored_object FOR SELECT TO {GUARD} USING (true);
GRANT USAGE ON SCHEMA ops TO {GUARD};
GRANT EXECUTE ON FUNCTION {OPS_FUNCTIONS} TO {GUARD};
ALTER FUNCTION storage.file_access(uuid) OWNER TO {GUARD};
ALTER FUNCTION storage.file_usage() OWNER TO {GUARD};
ALTER FUNCTION storage.space_usage(uuid) OWNER TO {GUARD};
REVOKE ALL ON FUNCTION storage.space_usage(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION storage.space_usage(uuid) TO utinix_api;
REVOKE ALL ON FUNCTION storage.file_access(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION storage.file_usage() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION storage.file_access(uuid) TO utinix_api;
GRANT EXECUTE ON FUNCTION storage.file_usage() TO utinix_api;
"""  # noqa: S608 - only module constants are interpolated

COMMENTS: dict[str, dict[str, str]] = {
    "file_entry": {
        "id": "PER: entry id",
        "org_id": "ORG: organisation",
        "owner_id": "PER: user whose space this is",
        "parent_id": "PER: folder it sits in; NULL at the top of the space",
        "kind": "PER: folder or file",
        "name": "PER: masked file or folder name (I-6)",
        "object_id": "PER: the stored bytes (storage.stored_object); NULL for a folder",
        "created_by": "PER: user who added it (an edit grantee may add to a shared folder)",
        "created_at": "PER: when it was added",
        "updated_at": "PER: last change",
        "trashed_at": "PER: when it was moved to the trash; purged 30 days later",
    },
    "file_share": {
        "id": "PER: share id",
        "org_id": "ORG: organisation",
        "entry_id": "PER: shared file or folder; a folder share covers everything inside",
        "grantee_user": "PER: user it is shared with",
        "grantee_group": "ORG: directory group it is shared with, as named in the session",
        "access": "PER: view or edit",
        "granted_by": "PER: owner who shared it",
        "created_at": "PER: when it was shared",
    },
    "file_quota": {
        "org_id": "ORG: organisation",
        "user_id": "PER: user the limit applies to",
        "bytes_limit": "ORG: storage limit in bytes; the default applies without a row",
        "set_by": "AUD: platform admin who set it",
        "updated_at": "AUD: last change",
    },
}


def upgrade() -> None:
    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{GUARD}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {GUARD} NOLOGIN; END IF; END $$"
    )
    op.execute(UPGRADE)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            op.execute(f"COMMENT ON COLUMN storage.{table}.{column} IS '{comment}'")


def downgrade() -> None:
    op.execute("DROP FUNCTION storage.file_usage()")
    op.execute("DROP FUNCTION storage.space_usage(uuid)")
    op.execute("DROP TABLE storage.file_quota, storage.file_share, storage.file_entry")
    op.execute("DROP INDEX conversation.attachment_object")
    op.execute("DROP FUNCTION storage.file_access(uuid)")
    op.execute("DROP FUNCTION storage.guard_file_entry()")
    op.execute("DROP POLICY object_files_guard ON storage.stored_object")
    op.execute(f"REVOKE ALL ON storage.stored_object FROM {GUARD}")
    op.execute(f"REVOKE USAGE ON SCHEMA storage FROM {GUARD}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION {OPS_FUNCTIONS} FROM {GUARD}")
    op.execute(f"REVOKE USAGE ON SCHEMA ops FROM {GUARD}")
    # Fails while user_space objects exist: release them first; a downgrade never drops files.
    op.execute("ALTER TABLE storage.stored_object DROP CONSTRAINT stored_object_owner_kind_check")
    op.execute(
        "ALTER TABLE storage.stored_object ADD CONSTRAINT stored_object_owner_kind_check "
        f"CHECK (owner_kind IN ({OWNER_KINDS_OLD}))"
    )
