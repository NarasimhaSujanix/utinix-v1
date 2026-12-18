"""Per-organisation data keys for `RST` columns (ADR 0013 rule 4, issue #178)

`RST` values (connector tokens first; HR and vigilance fields later) are encrypted in the
application before they reach Postgres: envelope encryption. Each organisation has a data key
(DEK) of 32 random bytes. The DEK is stored here only **wrapped** by the key-encryption key (KEK),
which lives outside the database (a deployment secret, later a KMS). A database dump therefore
holds ciphertext and wrapped keys, never a key that opens them.

Rows are immutable: nobody has `UPDATE` or `DELETE`. Rotation adds a new `version`; old
ciphertext names the version it was sealed with, so it stays readable until re-sealed. The API and
workers read and create keys only for the organisation in their request context.
"""

from __future__ import annotations

from alembic import op

revision: str = "0016_data_keys"
down_revision: str | None = "0015_storage_hardening"
branch_labels: str | None = None
depends_on: str | None = None

UPGRADE = """
CREATE TABLE ops.data_key (
    org_id uuid NOT NULL REFERENCES identity.org (id),
    version integer NOT NULL CHECK (version >= 1),
    kek_id text NOT NULL CHECK (kek_id ~ '^[a-z0-9][a-z0-9._:-]{0,63}$'),
    wrapped_key bytea NOT NULL CHECK (length(wrapped_key) BETWEEN 40 AND 4096),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, version)
);
ALTER TABLE ops.data_key ENABLE ROW LEVEL SECURITY;
ALTER TABLE ops.data_key FORCE ROW LEVEL SECURITY;
REVOKE ALL ON ops.data_key FROM PUBLIC;
GRANT SELECT, INSERT ON ops.data_key TO utinix_api, utinix_worker;
CREATE POLICY data_key_read ON ops.data_key FOR SELECT TO utinix_api, utinix_worker
    USING (org_id = (SELECT ops.current_org()));
CREATE POLICY data_key_create ON ops.data_key FOR INSERT TO utinix_api, utinix_worker
    WITH CHECK (org_id = (SELECT ops.current_org()));
"""

COMMENTS: dict[str, str] = {
    "org_id": "ORG: organisation the key belongs to",
    "version": "ORG: key version; ciphertext names the version that sealed it",
    "kek_id": "ORG: which key-encryption key wrapped this key (not the key itself)",
    "wrapped_key": "RST: the data key encrypted by the KEK; never stored unwrapped",
    "created_at": "ORG: when the key was made",
}


def upgrade() -> None:
    op.execute(UPGRADE)
    for column, comment in COMMENTS.items():
        op.execute(f"COMMENT ON COLUMN ops.data_key.{column} IS '{comment}'")


def downgrade() -> None:
    op.execute("DROP TABLE ops.data_key")
