"""Keystone sessions: the server side of the BFF session cookie (SH-13, AD-US-28, I-2, I-3)

The browser holds only an opaque, random session id in an HttpOnly cookie. This table holds its
sha256, never the id itself, so a database read cannot be replayed as a login. A session ends at
`expires_at` (absolute) or after `idle_timeout` without use, whichever comes first.

The API cannot read or write `identity.session` directly; it calls three functions:

- `identity.sign_in`: after Keystone has verified the identity provider's ID token. Creates or
  refreshes the user from the token's claims, replaces the user's directory (`idp`) group
  memberships with the token's groups (a group Utinix does not know maps to nothing), and opens
  a session. A suspended or departed user gets no session.
- `identity.resolve_session`: the verified caller for a session id hash, with its groups and
  live roles, or nothing. Touching the session moves its idle clock.
- `identity.end_session`: sign-out.

They are SECURITY DEFINER, owned by `utinix_keystone_owner` (NOLOGIN), because a sign-in
happens before the request has an organisation. Each function sets the organisation it works in
as transaction-local context first, and that role's policies check it, so row-level security
still backs every statement (the pattern of `retrieval.search_chunks`, ADR 0006).
"""

from __future__ import annotations

from alembic import op

revision: str = "0014_keystone_sessions"
down_revision: str | None = "0013_lens_ingestion_jobs"
branch_labels: str | None = None
depends_on: str | None = None

UPGRADE = """
CREATE TABLE identity.session (
    id_hash bytea PRIMARY KEY CHECK (length(id_hash) = 32),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    user_id uuid NOT NULL,
    csrf_hash bytea NOT NULL CHECK (length(csrf_hash) = 32),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    idle_timeout interval NOT NULL CHECK (idle_timeout > interval '0'),
    CHECK (expires_at > created_at),
    FOREIGN KEY (org_id, user_id) REFERENCES identity.app_user (org_id, id) ON DELETE CASCADE
);
CREATE INDEX session_by_user ON identity.session (user_id);
CREATE INDEX session_expiry ON identity.session (expires_at);
ALTER TABLE identity.session ENABLE ROW LEVEL SECURITY;
ALTER TABLE identity.session FORCE ROW LEVEL SECURITY;
REVOKE ALL ON identity.session FROM PUBLIC;

GRANT USAGE ON SCHEMA identity, ops TO utinix_keystone_owner;
GRANT EXECUTE ON FUNCTION ops.current_org(), ops.uuid7() TO utinix_keystone_owner;
GRANT SELECT, INSERT, UPDATE ON identity.app_user TO utinix_keystone_owner;
GRANT SELECT, INSERT, DELETE ON identity.group_member TO utinix_keystone_owner;
GRANT SELECT ON identity.user_group, identity.department, identity.role_assignment
    TO utinix_keystone_owner;
GRANT SELECT, INSERT, UPDATE, DELETE ON identity.session TO utinix_keystone_owner;
-- A session is found by its hash before its organisation is known; only these functions run
-- as this role, and nothing else is granted the table.
CREATE POLICY session_keystone ON identity.session TO utinix_keystone_owner
    USING (true) WITH CHECK (org_id = (SELECT ops.current_org()));
CREATE POLICY app_user_keystone ON identity.app_user TO utinix_keystone_owner
    USING (org_id = (SELECT ops.current_org())) WITH CHECK (org_id = (SELECT ops.current_org()));
CREATE POLICY group_member_keystone ON identity.group_member TO utinix_keystone_owner
    USING (org_id = (SELECT ops.current_org())) WITH CHECK (org_id = (SELECT ops.current_org()));
CREATE POLICY user_group_keystone ON identity.user_group FOR SELECT TO utinix_keystone_owner
    USING (org_id = (SELECT ops.current_org()));
CREATE POLICY department_keystone ON identity.department FOR SELECT TO utinix_keystone_owner
    USING (org_id = (SELECT ops.current_org()));
CREATE POLICY role_assignment_keystone ON identity.role_assignment FOR SELECT
    TO utinix_keystone_owner USING (org_id = (SELECT ops.current_org()));

CREATE FUNCTION identity.sign_in(
    p_org uuid, p_subject text, p_display_name text, p_email text, p_groups text[],
    p_session bytea, p_csrf bytea, p_expires timestamptz, p_idle interval)
RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    v_user uuid;
    v_status text;
BEGIN
    PERFORM set_config('app.org_id', p_org::text, true);
    INSERT INTO identity.app_user (org_id, idp_subject, display_name, email, last_seen_at)
    VALUES (p_org, p_subject, p_display_name, p_email, now())
    ON CONFLICT (org_id, idp_subject) DO UPDATE
        SET display_name = EXCLUDED.display_name,
            email = coalesce(EXCLUDED.email, identity.app_user.email),
            last_seen_at = now()
    RETURNING id, status INTO v_user, v_status;
    IF v_status <> 'active' THEN
        RETURN NULL;
    END IF;

    DELETE FROM identity.group_member gm
     USING identity.user_group g
     WHERE gm.user_id = v_user AND gm.source = 'idp' AND g.id = gm.group_id
       AND NOT (g.name = ANY (coalesce(p_groups, '{}')));
    INSERT INTO identity.group_member (org_id, group_id, user_id, source)
    SELECT p_org, g.id, v_user, 'idp'
      FROM identity.user_group g
     WHERE g.org_id = p_org AND g.source = 'idp'
       AND g.name = ANY (coalesce(p_groups, '{}'))
    ON CONFLICT (group_id, user_id) DO NOTHING;

    DELETE FROM identity.session WHERE expires_at <= now();
    INSERT INTO identity.session (id_hash, org_id, user_id, csrf_hash, expires_at, idle_timeout)
    VALUES (p_session, p_org, v_user, p_csrf, p_expires, p_idle);
    RETURN v_user;
END $$;

CREATE FUNCTION identity.resolve_session(p_session bytea)
RETURNS TABLE (org_id uuid, user_id uuid, subject text, display_name text,
               department text, groups text[], roles text[], csrf_hash bytea,
               expires_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    v_org uuid;
BEGIN
    SELECT s.org_id INTO v_org FROM identity.session s WHERE s.id_hash = p_session;
    IF v_org IS NULL THEN
        RETURN;
    END IF;
    PERFORM set_config('app.org_id', v_org::text, true);
    RETURN QUERY
    UPDATE identity.session s SET last_seen_at = now()
      FROM identity.app_user u
      LEFT JOIN identity.department d ON d.id = u.department_id
     WHERE s.id_hash = p_session AND u.id = s.user_id AND u.status = 'active'
       AND s.expires_at > now() AND s.last_seen_at + s.idle_timeout > now()
    RETURNING s.org_id, s.user_id, u.idp_subject, u.display_name, d.code,
        coalesce((SELECT array_agg(g.name ORDER BY g.name)
                    FROM identity.group_member gm JOIN identity.user_group g ON g.id = gm.group_id
                   WHERE gm.user_id = s.user_id), '{}'),
        coalesce((SELECT array_agg(r.role ORDER BY r.role) FROM identity.role_assignment r
                   WHERE r.user_id = s.user_id
                     AND (r.expires_at IS NULL OR r.expires_at > now())), '{}'),
        s.csrf_hash, s.expires_at;
END $$;

CREATE FUNCTION identity.end_session(p_session bytea)
RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    DELETE FROM identity.session WHERE id_hash = p_session;
    RETURN FOUND;
END $$;
"""

FUNCTIONS = (
    "sign_in(uuid, text, text, text, text[], bytea, bytea, timestamptz, interval)",
    "resolve_session(bytea)",
    "end_session(bytea)",
)

COMMENTS: dict[str, str] = {
    "id_hash": "ORG: sha256 of the session cookie value; the value itself is never stored",
    "org_id": "ORG: owning organisation",
    "user_id": "ORG: signed-in user",
    "csrf_hash": "ORG: sha256 of the CSRF token of the session",
    "created_at": "ORG: sign-in time",
    "last_seen_at": "ORG: last use; with idle_timeout, ends an idle session",
    "expires_at": "ORG: absolute end of the session",
    "idle_timeout": "ORG: how long the session may go unused",
}


OWNER = "utinix_keystone_owner"


def upgrade() -> None:
    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{OWNER}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {OWNER} NOLOGIN; END IF; END $$"
    )
    op.execute(UPGRADE)
    for fn in FUNCTIONS:
        op.execute(f"ALTER FUNCTION identity.{fn} OWNER TO {OWNER}")
        op.execute(f"REVOKE EXECUTE ON FUNCTION identity.{fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION identity.{fn} TO utinix_api")
    for column, comment in COMMENTS.items():
        op.execute(f"COMMENT ON COLUMN identity.session.{column} IS '{comment}'")


def downgrade() -> None:
    for fn in FUNCTIONS:
        op.execute(f"DROP FUNCTION identity.{fn}")
    op.execute("DROP TABLE identity.session")
    for table in ("app_user", "group_member", "user_group", "department", "role_assignment"):
        op.execute(f"DROP POLICY {table}_keystone ON identity.{table}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA identity FROM {OWNER}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION ops.current_org(), ops.uuid7() FROM {OWNER}")
    op.execute(f"REVOKE USAGE ON SCHEMA identity, ops FROM {OWNER}")
