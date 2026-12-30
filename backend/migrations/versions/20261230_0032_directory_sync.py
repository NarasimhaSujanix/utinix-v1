"""A directory sync can apply group changes to people who are signed in (#83, AD-US-28, I-5)

`identity.resolve_session` re-reads memberships on every request, but they changed only at
sign-in, so someone removed from a group kept its documents for up to the 8 h session. These
functions let Keystone's sync job (ADR 0011, decision 9) apply the directory between sign-ins,
without any grant on the tables:

- `identity.live_subjects`: who has a session that has not expired or gone idle.
- `identity.sync_groups`: makes a user's `idp` memberships exactly these full paths. Unknown
  paths map to nothing, an unknown user is ignored, and `local` memberships stay.
- `identity.end_user_sessions`: signs a user out everywhere. It never writes `app_user.status`:
  someone enabled again in the directory can sign in again.

All are SECURITY DEFINER, owned by `utinix_keystone_owner`, with the organisation set as
transaction-local context, as in 0014. `sign_in` and `sync_groups` both lock the user's row, so
one person's memberships are never replaced by two transactions at once.
"""

from __future__ import annotations

from alembic import op

revision: str = "0032_directory_sync"
down_revision: str | None = "0031_group_paths"
branch_labels: str | None = None
depends_on: str | None = None

OWNER = "utinix_keystone_owner"
FUNCTIONS = (
    "live_subjects(uuid)",
    "sync_groups(uuid, text, text[])",
    "end_user_sessions(uuid, text)",
)

UPGRADE = """
CREATE FUNCTION identity.live_subjects(p_org uuid)
RETURNS SETOF text LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    PERFORM set_config('app.org_id', p_org::text, true);
    RETURN QUERY
    SELECT u.idp_subject FROM identity.app_user u
     WHERE u.org_id = p_org AND EXISTS (
        SELECT 1 FROM identity.session s
         WHERE s.org_id = p_org AND s.user_id = u.id
           AND s.expires_at > now() AND s.last_seen_at + s.idle_timeout > now());
END $$;

CREATE FUNCTION identity.sync_groups(p_org uuid, p_subject text, p_groups text[])
RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    v_user uuid;
BEGIN
    PERFORM set_config('app.org_id', p_org::text, true);
    SELECT u.id INTO v_user FROM identity.app_user u
     WHERE u.org_id = p_org AND u.idp_subject = p_subject FOR NO KEY UPDATE;
    IF v_user IS NULL THEN
        RETURN;
    END IF;
    PERFORM identity.replace_idp_groups(p_org, v_user, ARRAY(
        SELECT g.id FROM identity.user_group g
         WHERE g.org_id = p_org AND g.source = 'idp' AND starts_with(g.external_id, '/')
           AND g.external_id = ANY (coalesce(p_groups, '{}'))));
END $$;

CREATE FUNCTION identity.end_user_sessions(p_org uuid, p_subject text)
RETURNS integer LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    v_ended integer;
BEGIN
    PERFORM set_config('app.org_id', p_org::text, true);
    DELETE FROM identity.session s USING identity.app_user u
     WHERE s.org_id = p_org AND u.org_id = p_org AND u.id = s.user_id
       AND u.idp_subject = p_subject;
    GET DIAGNOSTICS v_ended = ROW_COUNT;
    RETURN v_ended;
END $$;
"""


def upgrade() -> None:
    op.execute(UPGRADE)
    for fn in FUNCTIONS:
        op.execute(f"ALTER FUNCTION identity.{fn} OWNER TO {OWNER}")
        op.execute(f"REVOKE EXECUTE ON FUNCTION identity.{fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION identity.{fn} TO utinix_api")


def downgrade() -> None:
    for fn in FUNCTIONS:
        op.execute(f"DROP FUNCTION identity.{fn}")
