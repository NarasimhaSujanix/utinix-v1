"""Directory groups match on their full path, not on the last segment (#83, I-5)

`identity.sign_in` (0014) matched a directory group on `user_group.name`, and Keystone
sends only the last path segment, so `/north/billing` and `/south/billing` were one group and each
branch could read the other's documents. A value starting with `/` now matches
`user_group.external_id`, which holds the group's full path. A bare value still matches `name`:
that is what Keystone sends until it is changed to send paths, and a later migration removes it.

Existing `idp` groups hold a bare `external_id` (`hr`); it becomes the path Keycloak reports
(`/hr`). A group below another one gets its real path from the directory sync, not from here.

`identity.replace_idp_groups` holds the membership change on its own, for the directory sync that
follows (0032). Only functions of its owner may call it.

Revision number: kept as 0031, chained after `0030_gateway_request_cost` (#638), the head on
`main`; 0025 and 0035 are taken by open pull requests.
"""

from __future__ import annotations

from alembic import op

revision: str = "0031_group_paths"
down_revision: str | None = "0030_gateway_request_cost"
branch_labels: str | None = None
depends_on: str | None = None

OWNER = "utinix_keystone_owner"
HELPER = "replace_idp_groups(uuid, uuid, uuid[])"

# FORCE row-level security also binds the table's owner, who runs migrations without an
# organisation in context; it is off for the one UPDATE and back on in the same transaction.
_BACKFILL = """
ALTER TABLE identity.user_group NO FORCE ROW LEVEL SECURITY;
{update};
ALTER TABLE identity.user_group FORCE ROW LEVEL SECURITY;
"""
ADD_SLASH = _BACKFILL.format(
    update="UPDATE identity.user_group SET external_id = '/' || external_id "
    "WHERE source = 'idp' AND NOT starts_with(external_id, '/')"
)
# Only top-level paths had a bare form; a nested path stays as it is.
DROP_SLASH = _BACKFILL.format(
    update="UPDATE identity.user_group SET external_id = substr(external_id, 2) "
    "WHERE source = 'idp' AND external_id ~ '^/[^/]+$'"
)

REPLACE_GROUPS = """
CREATE FUNCTION identity.replace_idp_groups(p_org uuid, p_user uuid, p_group_ids uuid[])
RETURNS void LANGUAGE sql VOLATILE SET search_path = pg_catalog
BEGIN ATOMIC
    DELETE FROM identity.group_member gm
     WHERE gm.user_id = p_user AND gm.source = 'idp' AND gm.group_id <> ALL (p_group_ids);
    INSERT INTO identity.group_member (org_id, group_id, user_id, source)
    SELECT p_org, g, p_user, 'idp' FROM unnest(p_group_ids) AS g
    ON CONFLICT (group_id, user_id) DO NOTHING;
END;
"""

_SIGN_IN = """
CREATE OR REPLACE FUNCTION identity.sign_in(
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
@@GROUPS@@
    DELETE FROM identity.session WHERE expires_at <= now();
    INSERT INTO identity.session (id_hash, org_id, user_id, csrf_hash, expires_at, idle_timeout)
    VALUES (p_session, p_org, v_user, p_csrf, p_expires, p_idle);
    RETURN v_user;
END $$;
"""
SIGN_IN_BY_PATH = _SIGN_IN.replace(
    "@@GROUPS@@",
    """
    -- A value with a leading slash is a full path; a bare one is a leaf name (until Keystone
    -- sends paths). Neither can stand in for the other.
    PERFORM identity.replace_idp_groups(p_org, v_user, ARRAY(
        SELECT g.id FROM identity.user_group g
         WHERE g.org_id = p_org AND g.source = 'idp'
           AND ((starts_with(g.external_id, '/')
                 AND g.external_id = ANY (coalesce(p_groups, '{}')))
             OR (NOT starts_with(g.name, '/') AND g.name = ANY (coalesce(p_groups, '{}'))))));
""",
)
SIGN_IN_BY_NAME = _SIGN_IN.replace(  # as in 0014
    "@@GROUPS@@",
    """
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
""",
)

_COMMENT = "COMMENT ON COLUMN identity.user_group.external_id IS "


def upgrade() -> None:
    op.execute(ADD_SLASH)
    op.execute(REPLACE_GROUPS)
    op.execute(SIGN_IN_BY_PATH)
    op.execute(f"ALTER FUNCTION identity.{HELPER} OWNER TO {OWNER}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION identity.{HELPER} FROM PUBLIC")
    op.execute(
        f"{_COMMENT}'ORG: full group path in the identity provider, e.g. /north/billing (#83)'"
    )


def downgrade() -> None:
    op.execute(SIGN_IN_BY_NAME)
    op.execute(f"DROP FUNCTION identity.{HELPER}")
    op.execute(DROP_SLASH)
    op.execute(f"{_COMMENT}'ORG: group id or claim value in the identity provider'")
