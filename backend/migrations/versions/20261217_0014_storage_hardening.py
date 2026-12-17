"""Storage hardening: one row per owner, explained verdicts, no undelete, usage index

Fixes found when the BlobStore (ADR 0014) met the UI:

- **One row per owner, not per organisation.** Two chats attaching the same file shared one row,
  so deleting one chat released the other chat's attachment, and a file uploaded once as `ORG`
  and again as `PER` kept `ORG` (and got a download link). Rows are now unique per
  (org, owner, privacy class, content) among live rows; the bytes are still stored once.
- **A verdict says why.** `scan_engine` (engine and signature version) is recorded with every
  verdict and `scan_reason` with every block, so a user sees "password-protected PDF" and an
  auditor sees which signatures cleared a file. Both are set once, by the scanner, with the
  verdict.
- **No undelete.** A released row's bytes may already be gone, so `deleted_at` never goes back
  to NULL.
- **Usage per uploader** ("files 38/200" in the UI) is an index-only count.

Existing rows: scanned rows get `scan_engine = 'unknown'`, blocked rows `scan_reason =
'policy'`.
"""

from __future__ import annotations

from alembic import op

revision: str = "0014_storage_hardening"
down_revision: str | None = "0013_lens_ingestion_jobs"
branch_labels: str | None = None
depends_on: str | None = None

REASONS = ("malware", "active_content", "encrypted", "unsupported_type", "corrupt", "too_large",
           "policy")  # fmt: skip

KEEP_IDENTITY = """
CREATE OR REPLACE FUNCTION storage.keep_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.org_id, NEW.sha256, NEW.size_bytes, NEW.object_key, NEW.created_at)
       IS DISTINCT FROM (OLD.org_id, OLD.sha256, OLD.size_bytes, OLD.object_key, OLD.created_at)
    THEN
        RAISE EXCEPTION USING ERRCODE = '23514',
            MESSAGE = 'stored_object: org, hash, size, key and creation time are immutable';
    END IF;
    IF (NEW.scan_status, NEW.scan_engine, NEW.scan_reason)
       IS DISTINCT FROM (OLD.scan_status, OLD.scan_engine, OLD.scan_reason)
    THEN
        IF NOT ops.has_role('scanner') THEN
            RAISE EXCEPTION USING ERRCODE = '42501',
                MESSAGE = 'stored_object: only the scanner records a verdict';
        END IF;
        IF OLD.scan_status <> 'pending' THEN
            RAISE EXCEPTION USING ERRCODE = '23514',
                MESSAGE = 'stored_object: a scan verdict is final';
        END IF;
    END IF;
    IF OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS DISTINCT FROM OLD.deleted_at THEN
        RAISE EXCEPTION USING ERRCODE = '23514',
            MESSAGE = 'stored_object: a released object cannot be restored';
    END IF;
    RETURN NEW;
END $$;
"""

# 0005's version, restored on downgrade.
KEEP_IDENTITY_0005 = """
CREATE OR REPLACE FUNCTION storage.keep_identity() RETURNS trigger LANGUAGE plpgsql AS $$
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
"""

UPGRADE = """
ALTER TABLE storage.stored_object
    ADD COLUMN scan_engine text CHECK (scan_engine ~ '^[A-Za-z0-9._:/+-]{1,64}$'),
    ADD COLUMN scan_reason text CHECK (scan_reason IN (__REASONS__));

-- Backfill before the new trigger, which would refuse these updates.
UPDATE storage.stored_object SET scan_engine = 'unknown' WHERE scan_status <> 'pending';
UPDATE storage.stored_object SET scan_reason = 'policy' WHERE scan_status = 'blocked';

ALTER TABLE storage.stored_object
    ADD CONSTRAINT stored_object_engine_with_verdict
        CHECK ((scan_status = 'pending') = (scan_engine IS NULL)),
    ADD CONSTRAINT stored_object_reason_with_block
        CHECK ((scan_status = 'blocked') = (scan_reason IS NOT NULL));

CREATE UNIQUE INDEX stored_object_one_per_owner ON storage.stored_object
    (org_id, owner_kind, owner_id, privacy_class, sha256) NULLS NOT DISTINCT
    WHERE deleted_at IS NULL;
CREATE INDEX stored_object_usage ON storage.stored_object (org_id, created_by)
    INCLUDE (size_bytes) WHERE deleted_at IS NULL;

COMMENT ON COLUMN storage.stored_object.scan_engine IS
    'AUD: scanner and signature version behind the verdict, e.g. clamav:1.4/27512';
COMMENT ON COLUMN storage.stored_object.scan_reason IS
    'ORG: why a file was blocked; one of the reasons in the column check';
"""

DOWNGRADE = """
DROP INDEX storage.stored_object_usage;
DROP INDEX storage.stored_object_one_per_owner;
ALTER TABLE storage.stored_object
    DROP CONSTRAINT stored_object_reason_with_block,
    DROP CONSTRAINT stored_object_engine_with_verdict,
    DROP COLUMN scan_reason,
    DROP COLUMN scan_engine;
"""


def upgrade() -> None:
    op.execute(UPGRADE.replace("__REASONS__", ", ".join(f"'{r}'" for r in REASONS)))
    op.execute(KEEP_IDENTITY)
    op.execute("GRANT UPDATE (scan_engine, scan_reason) ON storage.stored_object TO utinix_worker")


def downgrade() -> None:
    op.execute(
        "REVOKE UPDATE (scan_engine, scan_reason) ON storage.stored_object FROM utinix_worker"
    )
    op.execute(KEEP_IDENTITY_0005)  # functions first: the old body names no dropped column
    op.execute(DOWNGRADE)
