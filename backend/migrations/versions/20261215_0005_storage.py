"""storage: one metadata row per object in SeaweedFS (ADR 0014)

Keys are content-addressed (`sha256/aa/bb/<sha256>`) and carry no names or owners; those live
here. The API registers an upload in quarantine; only the scan worker marks it clean or
blocked. A legal hold (set by a security admin) stops deletion.

Bytes are shared: one key can back rows in several orgs (ADR 0014, "stored once"). A row's
`deleted_at` means the row no longer uses the bytes. Before deleting the bytes themselves, the
BlobStore must call `storage.bytes_releasable(bucket, key)`, which looks across every org and
is false while any row still uses them or holds them under a legal hold.

Only the scanner (context role `scanner`) records a verdict or registers a clean original;
other workers register uploads in quarantine, or rebuildable `ut-derived` and `ut-artifacts`
files they produce themselves.
"""

from __future__ import annotations

from alembic import op

revision: str = "0005_storage"
down_revision: str | None = "0004_identity"

BUCKETS = ("ut-quarantine", "ut-documents", "ut-derived", "ut-user-files", "ut-artifacts")
OWNER_KINDS = ("document_version", "message", "project", "artifact", "test_set", "export")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


TABLE = f"""
CREATE TABLE storage.stored_object (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    bucket text NOT NULL CHECK (bucket IN ({_in(BUCKETS)})),
    object_key text NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    sniffed_mime text NOT NULL CHECK (sniffed_mime ~ '^[a-z]+/[a-z0-9.+-]+$'),
    scan_status text NOT NULL DEFAULT 'pending'
        CHECK (scan_status IN ('pending', 'clean', 'blocked')),
    privacy_class text NOT NULL CHECK (privacy_class IN ('PUB', 'ORG', 'PER', 'CPI', 'RST')),
    owner_kind text CHECK (owner_kind IN ({_in(OWNER_KINDS)})),
    owner_id uuid,
    display_name text CHECK (length(display_name) BETWEEN 1 AND 255),
    created_by uuid,
    retention_until timestamptz,
    legal_hold boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    scanned_at timestamptz,
    deleted_at timestamptz,
    CHECK (object_key = 'sha256/' || substr(sha256, 1, 2) || '/' || substr(sha256, 3, 2)
                        || '/' || sha256),
    CHECK ((owner_kind IS NULL) = (owner_id IS NULL)),
    CHECK ((scan_status = 'pending') = (scanned_at IS NULL)),
    -- Only scanned-clean objects leave quarantine.
    CHECK (bucket = 'ut-quarantine' OR scan_status = 'clean'),
    CHECK (NOT (legal_hold AND deleted_at IS NOT NULL))
);
CREATE INDEX stored_object_sha ON storage.stored_object (org_id, sha256);
CREATE INDEX stored_object_owner ON storage.stored_object (owner_kind, owner_id);
CREATE INDEX stored_object_pending ON storage.stored_object (created_at)
    WHERE scan_status = 'pending';
CREATE INDEX stored_object_expiring ON storage.stored_object (retention_until)
    WHERE deleted_at IS NULL AND NOT legal_hold;

-- The bytes behind a row never change: a different file is a different row.
CREATE FUNCTION storage.keep_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.org_id, NEW.sha256, NEW.size_bytes, NEW.object_key, NEW.created_at)
       IS DISTINCT FROM (OLD.org_id, OLD.sha256, OLD.size_bytes, OLD.object_key, OLD.created_at)
    THEN
        RAISE EXCEPTION USING ERRCODE = '23514',
            MESSAGE = 'stored_object: org, hash, size, key and creation time are immutable';
    END IF;
    IF NEW.scan_status <> OLD.scan_status AND NOT ops.has_role('scanner') THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'stored_object: only the scanner records a verdict';
    END IF;
    IF OLD.scan_status <> 'pending' AND NEW.scan_status <> OLD.scan_status THEN
        RAISE EXCEPTION USING ERRCODE = '23514',
            MESSAGE = 'stored_object: a scan verdict is final';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER stored_object_keep_identity BEFORE UPDATE ON storage.stored_object
    FOR EACH ROW EXECUTE FUNCTION storage.keep_identity();
CREATE INDEX stored_object_key ON storage.stored_object (bucket, object_key);
"""

# True when no row in any org still uses these bytes or holds them; checked before deleting.
RELEASE_CHECK = """
CREATE FUNCTION storage.bytes_releasable(p_bucket text, p_key text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT NOT EXISTS (SELECT 1 FROM storage.stored_object o
                        WHERE o.bucket = p_bucket AND o.object_key = p_key
                          AND (o.deleted_at IS NULL OR o.legal_hold)) $$;
"""

GUARD = "utinix_storage_guard"  # owns bytes_releasable; sees key and status of every org's rows

COMMENTS = {
    "id": "ORG: UUIDv7 identifier",
    "org_id": "ORG: owning organisation; RLS key",
    "bucket": "ORG: SeaweedFS bucket (ADR 0014); ut-quarantine until scanned clean",
    "object_key": "ORG: content-addressed key sha256/aa/bb/<sha256>; no names or owners",
    "sha256": "ORG: SHA-256 of the bytes, lowercase hex",
    "size_bytes": "ORG: object size",
    "sniffed_mime": "ORG: MIME type from magic bytes, not from the file name",
    "scan_status": "ORG: pending, clean or blocked (virus and active-content scan)",
    "privacy_class": "ORG: privacy class of the content (PUB ORG PER CPI RST)",
    "owner_kind": "ORG: what owns the object; reading it needs read access to the owner",
    "owner_id": "ORG: id of the owning row",
    "display_name": "PER: original file name, masked like user text (I-6); never logged",
    "created_by": "PER: user who uploaded it; NULL for system files",
    "retention_until": "ORG: earliest deletion time from the retention policy",
    "legal_hold": "AUD: true while a legal hold exists; deletion is refused",
    "created_at": "AUD: upload time",
    "scanned_at": "AUD: time of the scan verdict",
    "deleted_at": "AUD: time this row stopped using the bytes (see bytes_releasable)",
}

ORG = "org_id = (SELECT ops.current_org())"


def upgrade() -> None:
    op.execute("CREATE SCHEMA storage")
    op.execute("COMMENT ON SCHEMA storage IS 'Vault: metadata for object storage (ADR 0014)'")
    op.execute("REVOKE ALL ON SCHEMA storage FROM PUBLIC")
    op.execute(TABLE)
    op.execute(RELEASE_CHECK)
    for column, comment in COMMENTS.items():
        quoted = comment.replace("'", "''")
        op.execute(f"COMMENT ON COLUMN storage.stored_object.{column} IS '{quoted}'")

    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{GUARD}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {GUARD} NOLOGIN; END IF; END $$"
    )
    op.execute("REVOKE EXECUTE ON FUNCTION storage.keep_identity() FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA storage TO utinix_api, utinix_worker")
    op.execute("GRANT SELECT, INSERT ON storage.stored_object TO utinix_api, utinix_worker")
    op.execute("GRANT UPDATE (legal_hold) ON storage.stored_object TO utinix_api")
    op.execute(
        "GRANT UPDATE (bucket, scan_status, scanned_at, owner_kind, owner_id, retention_until, "
        "deleted_at) ON storage.stored_object TO utinix_worker"
    )
    op.execute("ALTER TABLE storage.stored_object ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE storage.stored_object FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY object_read ON storage.stored_object FOR SELECT "
        f"TO utinix_api, utinix_worker USING ({ORG})"
    )
    # Uploads always land in quarantine, unscanned.
    op.execute(
        "CREATE POLICY object_upload ON storage.stored_object FOR INSERT TO utinix_api WITH CHECK "
        f"({ORG} AND bucket = 'ut-quarantine' AND scan_status = 'pending' AND NOT legal_hold)"
    )
    op.execute(
        "CREATE POLICY object_worker_insert ON storage.stored_object FOR INSERT "
        f"TO utinix_worker WITH CHECK ({ORG} AND ("
        "(bucket = 'ut-quarantine' AND scan_status = 'pending') "
        "OR bucket IN ('ut-derived', 'ut-artifacts') OR (SELECT ops.has_role('scanner'))))"
    )
    op.execute(
        "CREATE POLICY object_worker_update ON storage.stored_object FOR UPDATE "
        f"TO utinix_worker USING ({ORG}) WITH CHECK ({ORG})"
    )
    op.execute(
        "CREATE POLICY object_legal_hold ON storage.stored_object FOR UPDATE TO utinix_api "
        f"USING ({ORG} AND (SELECT ops.has_role('security_admin'))) WITH CHECK ({ORG})"
    )

    # The release check reads only bucket, key, deleted_at and legal_hold, across orgs.
    op.execute(f"GRANT USAGE ON SCHEMA storage TO {GUARD}")
    op.execute(
        f"GRANT SELECT (bucket, object_key, deleted_at, legal_hold) ON storage.stored_object "
        f"TO {GUARD}"
    )
    op.execute(
        f"CREATE POLICY object_release_check ON storage.stored_object FOR SELECT TO {GUARD} "
        "USING (true)"
    )
    op.execute(f"ALTER FUNCTION storage.bytes_releasable(text, text) OWNER TO {GUARD}")
    op.execute("REVOKE ALL ON FUNCTION storage.bytes_releasable(text, text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION storage.bytes_releasable(text, text) TO utinix_worker")


def downgrade() -> None:
    op.execute("DROP SCHEMA storage CASCADE")
