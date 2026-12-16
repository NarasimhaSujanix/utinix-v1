"""ops foundation: UUIDv7, request context, feature flags, job leases, outbox

Shared by every later schema (SCHEMA.md "Rules for every table"). The request context replaces
reading `current_setting(...)` in each policy: nothing set means no org and no groups, so every
policy returns zero rows (fail closed).
"""

from __future__ import annotations

from alembic import op

revision: str = "0003_ops_foundation"
down_revision: str | None = "0002_retrieval_function_roles"

APP_ROLES = "utinix_api, utinix_worker"

FUNCTIONS = r"""
CREATE FUNCTION ops.uuid7() RETURNS uuid LANGUAGE sql VOLATILE AS $$
    -- RFC 9562 version 7: 48-bit Unix milliseconds, then random bits (v4 with version bits 0111).
    SELECT encode(set_bit(set_bit(overlay(uuid_send(gen_random_uuid()) PLACING
        substring(int8send(floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint) FROM 3)
        FROM 1 FOR 6), 52, 1), 53, 1), 'hex')::uuid
$$;

CREATE FUNCTION ops.set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

-- Called by Vault once per transaction with Keystone's verified session (I-2).
CREATE FUNCTION ops.set_request_context(p_org uuid, p_user uuid, p_groups text[], p_roles text[])
RETURNS void LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM unnest(coalesce(p_groups, '{}') || coalesce(p_roles, '{}')) g
               WHERE g IS NULL OR g = '' OR g LIKE '%,%') THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'set_request_context: group and role names must be non-empty, without commas';
    END IF;
    PERFORM set_config('app.org_id', coalesce(p_org::text, ''), true),
            set_config('app.user_id', coalesce(p_user::text, ''), true),
            set_config('app.user_groups', array_to_string(coalesce(p_groups, '{}'), ','), true),
            set_config('app.user_roles', array_to_string(coalesce(p_roles, '{}'), ','), true);
END $$;

CREATE FUNCTION ops.current_org() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.org_id', true), '')::uuid $$;
CREATE FUNCTION ops.current_user_id() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;
CREATE FUNCTION ops.current_groups() RETURNS text[] LANGUAGE sql STABLE AS $$
    SELECT coalesce(string_to_array(nullif(current_setting('app.user_groups', true), ''), ','),
                    '{}') $$;
CREATE FUNCTION ops.current_roles() RETURNS text[] LANGUAGE sql STABLE AS $$
    SELECT coalesce(string_to_array(nullif(current_setting('app.user_roles', true), ''), ','),
                    '{}') $$;
CREATE FUNCTION ops.has_role(p_role text) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT p_role = ANY (ops.current_roles()) $$;

-- One runner per periodic job: take the lease if free, expired, or already ours.
CREATE FUNCTION ops.acquire_lease(p_name text, p_holder text, p_ttl interval)
RETURNS boolean LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF ops.current_org() IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'acquire_lease: set the request context (org) first';
    END IF;
    INSERT INTO ops.job_lease AS l (org_id, name, holder, expires_at)
    VALUES (ops.current_org(), p_name, p_holder, clock_timestamp() + p_ttl)
    ON CONFLICT (org_id, name) DO UPDATE
        SET holder = excluded.holder, expires_at = excluded.expires_at
        WHERE l.expires_at < clock_timestamp() OR l.holder = excluded.holder;
    RETURN FOUND;
END $$;
"""

TABLES = """
CREATE TABLE ops.feature_flag (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    key text NOT NULL CHECK (key ~ '^[a-z][a-z0-9_.]{2,79}$'),
    enabled boolean NOT NULL DEFAULT false,
    owner text NOT NULL CHECK (length(owner) BETWEEN 1 AND 80),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, key)
);
CREATE TABLE ops.job_lease (
    org_id uuid NOT NULL,
    name text NOT NULL CHECK (name ~ '^[a-z][a-z0-9_.]{2,79}$'),
    holder text NOT NULL CHECK (length(holder) BETWEEN 1 AND 200),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (org_id, name)
);
CREATE TABLE ops.outbox (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    topic text NOT NULL CHECK (topic ~ '^[a-z][a-z0-9_]*\\.[a-z][a-z0-9_.]*$'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    available_at timestamptz NOT NULL DEFAULT now(),
    sent_at timestamptz,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    last_error_code text CHECK (length(last_error_code) <= 80)
);
CREATE INDEX outbox_pending ON ops.outbox (available_at) WHERE sent_at IS NULL;
CREATE TRIGGER feature_flag_updated_at BEFORE UPDATE ON ops.feature_flag
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
"""

ORG_ID = "ORG: owning organisation; RLS key"
COMMENTS: dict[str, dict[str, str]] = {
    "feature_flag": {
        "id": "ORG: UUIDv7 identifier",
        "org_id": ORG_ID,
        "key": "ORG: flag name, e.g. 'chat.modes'",
        "enabled": "ORG: whether the capability is on",
        "owner": "ORG: owning layer or team (DoD 9), never a person's name",
        "expires_at": "ORG: date the flag must be removed by (DoD 9)",
        "created_at": "ORG: row creation time",
        "updated_at": "ORG: last change time",
    },
    "job_lease": {
        "org_id": ORG_ID,
        "name": "ORG: periodic job name",
        "holder": "ORG: worker instance id holding the lease",
        "expires_at": "ORG: lease end; another worker may take it after this",
    },
    "outbox": {
        "id": "ORG: UUIDv7 identifier",
        "org_id": ORG_ID,
        "topic": "ORG: destination, e.g. 'audit.event'",
        "payload": "AUD: event to deliver; ids, enums and HMACs only, never content (I-1)",
        "created_at": "AUD: time the change committed",
        "available_at": "ORG: earliest delivery time (retry backoff)",
        "sent_at": "ORG: delivery time; NULL while pending",
        "attempts": "ORG: delivery attempts so far",
        "last_error_code": "ORG: last delivery error class, never a message",
    },
}

ORG_POLICY = "org_id = (SELECT ops.current_org())"


def upgrade() -> None:
    op.execute("CREATE SCHEMA ops")
    op.execute("COMMENT ON SCHEMA ops IS 'Vault: request context, flags, leases, outbox'")
    op.execute("REVOKE ALL ON SCHEMA ops FROM PUBLIC")
    op.execute(FUNCTIONS)
    op.execute(TABLES)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN ops.{table}.{column} IS '{quoted}'")

    op.execute(f"GRANT USAGE ON SCHEMA ops TO {APP_ROLES}")
    op.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA ops FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA ops TO {APP_ROLES}")
    op.execute(f"GRANT SELECT ON ops.feature_flag TO {APP_ROLES}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON ops.job_lease TO {APP_ROLES}")
    op.execute(f"GRANT INSERT ON ops.outbox TO {APP_ROLES}")
    # The relay drains it: it may read every org's pending rows and mark delivery, but never
    # change what an event says, which org it belongs to or where it goes (ADR 0013).
    op.execute("GRANT SELECT ON ops.outbox TO utinix_worker")
    op.execute(
        "GRANT UPDATE (sent_at, attempts, available_at, last_error_code) ON ops.outbox "
        "TO utinix_worker"
    )

    for table in COMMENTS:
        op.execute(f"ALTER TABLE ops.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE ops.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_org ON ops.{table} TO {APP_ROLES} "
            f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
        )
    # The relay delivers every org's pending rows; payloads carry no content (I-1).
    op.execute("CREATE POLICY outbox_relay ON ops.outbox FOR SELECT TO utinix_worker USING (true)")
    op.execute(
        "CREATE POLICY outbox_relay_update ON ops.outbox FOR UPDATE TO utinix_worker "
        "USING (sent_at IS NULL) WITH CHECK (true)"
    )


def downgrade() -> None:
    op.execute("DROP SCHEMA ops CASCADE")
