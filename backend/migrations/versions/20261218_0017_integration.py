"""The `integration` schema: connectors, connections and their tokens, sync cursors (#178)

Connector OAuth tokens live in `integration.connection`, sealed by Vault before they reach
Postgres (`RST`, envelope-encrypted with the org's data key, ADR 0013 rule 4). A check rejects
anything in a token column that is not a sealed value, so a bug cannot store a token in clear.

**Token epoch.** Every connection carries `token_epoch`. Revoking deletes both ciphertexts and
must move the epoch forward; new tokens after a revoke need a newer epoch again. The epoch is
part of each sealed value's associated data, so a ciphertext from an older epoch cannot be opened
even if a copy survived. Callers re-read the row on every tool call; nothing caches a token.

**Who sees what (RLS).** Only the connection's own organisation. Inside it, a personal
connection (`owner_user_id` set) is visible to its owner and to platform and security admins;
a shared one (`owner_user_id` NULL) is visible to the org but created and changed only by a
platform admin. Workers (Relay refresh, sync) act for the org in their context.
"""

from __future__ import annotations

from alembic import op

revision: str = "0017_integration"
down_revision: str | None = "0016_data_keys"
branch_labels: str | None = None
depends_on: str | None = None

ORG = "org_id = (SELECT ops.current_org())"
ADMIN = "((SELECT ops.has_role('platform_admin')) OR (SELECT ops.has_role('security_admin')))"
MINE = "owner_user_id = (SELECT ops.current_user_id())"
SEALED = "(get_byte({c}, 0) = 1 AND length({c}) >= 34)"

UPGRADE = f"""
CREATE SCHEMA integration;
REVOKE ALL ON SCHEMA integration FROM PUBLIC;
GRANT USAGE ON SCHEMA integration TO utinix_api, utinix_worker;

CREATE TABLE integration.connector (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    slug text NOT NULL CHECK (slug ~ '^[a-z][a-z0-9-]{{1,62}}$'),
    display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 120),
    kind text NOT NULL CHECK (kind IN ('mcp', 'oauth_api', 'portal')),
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, slug),
    UNIQUE (org_id, id)
);

CREATE TABLE integration.connection (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    connector_id uuid NOT NULL,
    owner_user_id uuid,
    status text NOT NULL DEFAULT 'connected'
        CHECK (status IN ('connected', 'expired', 'error', 'revoked')),
    token_epoch bigint NOT NULL DEFAULT 1 CHECK (token_epoch >= 1),
    access_token bytea CHECK (access_token IS NULL OR {SEALED.format(c="access_token")}),
    refresh_token bytea CHECK (refresh_token IS NULL OR {SEALED.format(c="refresh_token")}),
    access_expires_at timestamptz,
    scopes text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(scopes) <= 64),
    connected_by uuid NOT NULL,
    connected_at timestamptz NOT NULL DEFAULT now(),
    revoked_by uuid,
    revoked_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id),
    FOREIGN KEY (org_id, connector_id) REFERENCES integration.connector (org_id, id),
    FOREIGN KEY (org_id, owner_user_id) REFERENCES identity.app_user (org_id, id),
    CHECK ((status = 'revoked') = (revoked_at IS NOT NULL)),
    CHECK ((revoked_at IS NULL) = (revoked_by IS NULL)),
    CHECK (status <> 'revoked' OR (access_token IS NULL AND refresh_token IS NULL)),
    CHECK (status <> 'connected' OR access_token IS NOT NULL)
);
CREATE UNIQUE INDEX connection_one_live ON integration.connection
    (org_id, connector_id, owner_user_id) NULLS NOT DISTINCT WHERE status <> 'revoked';
CREATE INDEX connection_by_owner ON integration.connection (org_id, owner_user_id);

CREATE TABLE integration.sync_cursor (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    connection_id uuid NOT NULL,
    resource text NOT NULL CHECK (length(resource) BETWEEN 1 AND 200),
    position text CHECK (length(position) <= 2000),
    synced_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (connection_id, resource),
    FOREIGN KEY (org_id, connection_id) REFERENCES integration.connection (org_id, id)
        ON DELETE CASCADE
);

CREATE FUNCTION integration.guard_connection() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.id, NEW.org_id, NEW.connector_id, NEW.owner_user_id, NEW.connected_by,
        NEW.connected_at) IS DISTINCT FROM
       (OLD.id, OLD.org_id, OLD.connector_id, OLD.owner_user_id, OLD.connected_by,
        OLD.connected_at) THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'a connection''s identity and owner are immutable';
    END IF;
    IF NEW.token_epoch < OLD.token_epoch THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'token epoch only moves forward';
    END IF;
    IF (NEW.status = 'revoked') <> (OLD.status = 'revoked')
       AND NEW.token_epoch <= OLD.token_epoch THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'revoking or reconnecting must move the token epoch forward';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER connection_guard BEFORE UPDATE ON integration.connection
    FOR EACH ROW EXECUTE FUNCTION integration.guard_connection();
CREATE TRIGGER connector_updated_at BEFORE UPDATE ON integration.connector
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
CREATE TRIGGER connection_updated_at BEFORE UPDATE ON integration.connection
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
CREATE TRIGGER sync_cursor_updated_at BEFORE UPDATE ON integration.sync_cursor
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();

ALTER TABLE integration.connector ENABLE ROW LEVEL SECURITY;
ALTER TABLE integration.connector FORCE ROW LEVEL SECURITY;
ALTER TABLE integration.connection ENABLE ROW LEVEL SECURITY;
ALTER TABLE integration.connection FORCE ROW LEVEL SECURITY;
ALTER TABLE integration.sync_cursor ENABLE ROW LEVEL SECURITY;
ALTER TABLE integration.sync_cursor FORCE ROW LEVEL SECURITY;

GRANT SELECT ON integration.connector TO utinix_api, utinix_worker;
GRANT INSERT, UPDATE (display_name, enabled) ON integration.connector TO utinix_api;
CREATE POLICY connector_read ON integration.connector FOR SELECT TO utinix_api, utinix_worker
    USING ({ORG});
CREATE POLICY connector_add ON integration.connector FOR INSERT TO utinix_api
    WITH CHECK ({ORG} AND (SELECT ops.has_role('platform_admin')));
CREATE POLICY connector_edit ON integration.connector FOR UPDATE TO utinix_api
    USING ({ORG} AND (SELECT ops.has_role('platform_admin'))) WITH CHECK ({ORG});

GRANT SELECT, INSERT ON integration.connection TO utinix_api;
GRANT SELECT ON integration.connection TO utinix_worker;
GRANT UPDATE (status, token_epoch, access_token, refresh_token, access_expires_at, scopes,
              revoked_by, revoked_at) ON integration.connection TO utinix_api, utinix_worker;
CREATE POLICY connection_read ON integration.connection FOR SELECT TO utinix_api
    USING ({ORG} AND (owner_user_id IS NULL OR {MINE} OR {ADMIN}));
CREATE POLICY connection_add ON integration.connection FOR INSERT TO utinix_api
    WITH CHECK ({ORG} AND connected_by = (SELECT ops.current_user_id())
                AND ({MINE} OR (owner_user_id IS NULL
                                AND (SELECT ops.has_role('platform_admin')))));
CREATE POLICY connection_change ON integration.connection FOR UPDATE TO utinix_api
    USING ({ORG} AND ({MINE} OR {ADMIN})) WITH CHECK ({ORG});
CREATE POLICY connection_worker ON integration.connection FOR ALL TO utinix_worker
    USING ({ORG}) WITH CHECK ({ORG});

GRANT SELECT ON integration.sync_cursor TO utinix_api;
GRANT SELECT, INSERT, UPDATE (position, synced_at) ON integration.sync_cursor TO utinix_worker;
CREATE POLICY cursor_read ON integration.sync_cursor FOR SELECT TO utinix_api
    USING ({ORG} AND EXISTS (SELECT 1 FROM integration.connection c
                             WHERE c.id = connection_id));
CREATE POLICY cursor_worker ON integration.sync_cursor FOR ALL TO utinix_worker
    USING ({ORG}) WITH CHECK ({ORG});
"""  # noqa: S608 - only module constants are interpolated

COMMENTS: dict[str, dict[str, str]] = {
    "connector": {
        "id": "ORG: connector id",
        "org_id": "ORG: owning organisation",
        "slug": "ORG: stable name, e.g. sharepoint or servicenow",
        "display_name": "ORG: name shown in the catalog",
        "kind": "ORG: mcp, oauth_api or portal",
        "enabled": "ORG: switched off for every assistant when false",
        "created_at": "ORG: when it was added",
        "updated_at": "ORG: last change",
    },
    "connection": {
        "id": "ORG: connection id; bound into every sealed token",
        "org_id": "ORG: owning organisation",
        "connector_id": "ORG: which connector",
        "owner_user_id": "ORG: the person whose account this is; NULL when shared by the org",
        "status": "ORG: connected, expired, error or revoked",
        "token_epoch": "ORG: moves forward on every revoke and reconnect; old tokens never open",
        "access_token": "RST: OAuth access token, sealed with the org data key; never clear",
        "refresh_token": "RST: OAuth refresh token, sealed with the org data key; never clear",
        "access_expires_at": "ORG: when the access token expires",
        "scopes": "ORG: OAuth scopes granted",
        "connected_by": "ORG: user who connected it",
        "connected_at": "ORG: when it was connected",
        "revoked_by": "ORG: user who revoked it",
        "revoked_at": "ORG: when it was revoked",
        "updated_at": "ORG: last change",
    },
    "sync_cursor": {
        "id": "ORG: cursor id",
        "org_id": "ORG: owning organisation",
        "connection_id": "ORG: whose sync this is",
        "resource": "ORG: source-system container being synced (drive, site, mailbox id)",
        "position": "ORG: opaque delta position from the source system; no content",
        "synced_at": "ORG: last successful sync",
        "updated_at": "ORG: last change",
    },
}


def upgrade() -> None:
    op.execute(UPGRADE)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            op.execute(f"COMMENT ON COLUMN integration.{table}.{column} IS '{comment}'")


def downgrade() -> None:
    op.execute("DROP SCHEMA integration CASCADE")
