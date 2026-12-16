"""identity: org, department, app_user, user_group, group_member, role_assignment

Keystone writes these from SSO login and directory sync (AD-US-28); admin roles are seeded
(AD-US-17). Names and emails are PER; nothing here is ever logged (I-1).

Who may write (request context roles, set by Vault from Keystone's verified session):
- users, departments, groups and memberships: `directory_sync` (Keystone's SSO login and
  directory sync; a context role, never assignable) or a platform or security admin.
  Membership decides which documents a user can retrieve (I-5), so it is not self-service.
- role grants: a platform admin grants any role; a security admin grants the others; nobody
  grants to themselves.
- `org.release_gate_pct` and the other org settings: no API write. They are policy values and
  change only by applying an approved ChangeRequest (I-9), in the governance migration.
Every reference stays inside one org: foreign keys carry `org_id`.
"""

from __future__ import annotations

from alembic import op

revision: str = "0004_identity"
down_revision: str | None = "0003_ops_foundation"

ADMIN_ROLES = (
    "platform_admin",
    "security_admin",
    "assistant_owner",
    "knowledge_owner",
    "budget_owner",
    "auditor",
    "member",
)
_ROLE_LIST = ", ".join(f"'{r}'" for r in ADMIN_ROLES)
NAME = "CHECK (name ~ '^[^,]{1,120}$')"  # commas would break the group filter (ADR 0006)

TABLES = f"""
CREATE TABLE identity.org (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{{1,62}}$'),
    release_gate_pct numeric(5, 2) NOT NULL DEFAULT 90 CHECK (release_gate_pct BETWEEN 0 AND 100),
    second_approver_threshold integer NOT NULL DEFAULT 1 CHECK (second_approver_threshold >= 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE identity.department (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    code text NOT NULL CHECK (code ~ '^[A-Za-z0-9][A-Za-z0-9_-]{{0,39}}$'),
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    UNIQUE (org_id, code),
    UNIQUE (org_id, id)
);
CREATE TABLE identity.app_user (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    idp_subject text NOT NULL CHECK (length(idp_subject) BETWEEN 1 AND 255),
    display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
    email text CHECK (email ~ '^[^@\\s]+@[^@\\s]+$'),
    department_id uuid,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'left')),
    last_seen_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, idp_subject),
    UNIQUE (org_id, id),
    FOREIGN KEY (org_id, department_id) REFERENCES identity.department (org_id, id)
);
CREATE TABLE identity.user_group (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    name text NOT NULL {NAME},
    source text NOT NULL CHECK (source IN ('idp', 'local')),
    external_id text CHECK (length(external_id) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, name),
    UNIQUE (org_id, id),
    CHECK (source = 'local' OR external_id IS NOT NULL)
);
CREATE UNIQUE INDEX user_group_external ON identity.user_group (org_id, external_id)
    WHERE external_id IS NOT NULL;
CREATE TABLE identity.group_member (
    org_id uuid NOT NULL REFERENCES identity.org (id),
    group_id uuid NOT NULL,
    user_id uuid NOT NULL,
    source text NOT NULL CHECK (source IN ('idp', 'local')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, user_id),
    FOREIGN KEY (org_id, group_id) REFERENCES identity.user_group (org_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, user_id) REFERENCES identity.app_user (org_id, id) ON DELETE CASCADE
);
CREATE INDEX group_member_user ON identity.group_member (user_id);
CREATE TABLE identity.role_assignment (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    user_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ({_ROLE_LIST})),
    granted_by uuid,
    granted_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    UNIQUE (user_id, role),
    CHECK (granted_by IS NULL OR granted_by <> user_id),
    CHECK (expires_at IS NULL OR expires_at > granted_at),
    FOREIGN KEY (org_id, user_id) REFERENCES identity.app_user (org_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, granted_by) REFERENCES identity.app_user (org_id, id)
);
CREATE TRIGGER org_updated_at BEFORE UPDATE ON identity.org
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
CREATE TRIGGER app_user_updated_at BEFORE UPDATE ON identity.app_user
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
"""

ID = "ORG: UUIDv7 identifier"
ORG_ID = "ORG: owning organisation; RLS key"
CREATED = "ORG: row creation time"
SOURCE = "ORG: 'idp' (directory sync) or 'local' (created in the console)"
COMMENTS: dict[str, dict[str, str]] = {
    "org": {
        "id": "ORG: UUIDv7 identifier; the org_id of every other row",
        "name": "ORG: organisation name",
        "slug": "ORG: short unique name used in URLs",
        "release_gate_pct": "ORG: minimum golden-set score to promote an assistant (AD-PF-01)",
        "second_approver_threshold": "ORG: approvals needed for gate-affecting changes",
        "created_at": CREATED,
        "updated_at": "ORG: last change time",
    },
    "department": {
        "id": ID,
        "org_id": ORG_ID,
        "code": "ORG: department code from the directory",
        "name": "ORG: department name",
    },
    "app_user": {
        "id": ID,
        "org_id": ORG_ID,
        "idp_subject": "PER: subject claim from the identity provider; the login key",
        "display_name": "PER: name shown in the console; never logged",
        "email": "PER: work email; never logged, never a login key",
        "department_id": "ORG: department",
        "status": "ORG: active, suspended or left (JML)",
        "last_seen_at": "PER: last sign-in time",
        "created_at": CREATED,
        "updated_at": "ORG: last change time",
    },
    "user_group": {
        "id": ID,
        "org_id": ORG_ID,
        "name": "ORG: group name used in document audiences; no commas",
        "source": SOURCE,
        "external_id": "ORG: group id or claim value in the identity provider",
        "created_at": CREATED,
    },
    "group_member": {
        "org_id": ORG_ID,
        "group_id": "ORG: group",
        "user_id": "PER: member",
        "source": SOURCE,
        "created_at": CREATED,
    },
    "role_assignment": {
        "id": ID,
        "org_id": ORG_ID,
        "user_id": "PER: user holding the role",
        "role": "ORG: admin role from the seeded list (AD-US-17)",
        "granted_by": "PER: admin who granted it; never the holder",
        "granted_at": "AUD: grant time",
        "expires_at": "ORG: optional end of the grant",
    },
}

ORG = "org_id = (SELECT ops.current_org())"
DIRECTORY_WRITER = (
    "((SELECT ops.has_role('directory_sync')) OR (SELECT ops.has_role('platform_admin')) "
    "OR (SELECT ops.has_role('security_admin')))"
)
# A platform admin manages any role; a security admin every role but the two admin roles.
ROLE_MANAGER = (
    "((SELECT ops.has_role('platform_admin')) OR ((SELECT ops.has_role('security_admin')) "
    "AND role NOT IN ('platform_admin', 'security_admin')))"
)
GRANTER = (
    f"{ROLE_MANAGER} AND granted_by = (SELECT ops.current_user_id()) "  # noqa: S608 - constant SQL
    "AND user_id IS DISTINCT FROM (SELECT ops.current_user_id())"
)


def upgrade() -> None:
    op.execute("CREATE SCHEMA identity")
    op.execute("COMMENT ON SCHEMA identity IS 'Vault for Keystone: orgs, users, groups, roles'")
    op.execute("REVOKE ALL ON SCHEMA identity FROM PUBLIC")
    op.execute(TABLES)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN identity.{table}.{column} IS '{quoted}'")

    op.execute("GRANT USAGE ON SCHEMA identity TO utinix_api")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA identity TO utinix_api")
    op.execute(
        "GRANT INSERT, UPDATE ON identity.department, identity.app_user, identity.user_group "
        "TO utinix_api"
    )
    op.execute("GRANT INSERT, DELETE ON identity.group_member TO utinix_api")
    op.execute("GRANT INSERT, DELETE ON identity.role_assignment TO utinix_api")
    # No UPDATE on identity.org: its settings are policy values (I-9), see the docstring.

    for table in COMMENTS:
        op.execute(f"ALTER TABLE identity.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE identity.{table} FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY org_own ON identity.org TO utinix_api "
        "USING (id = (SELECT ops.current_org())) WITH CHECK (id = (SELECT ops.current_org()))"
    )
    for table in ("department", "app_user", "user_group", "group_member"):
        op.execute(
            f"CREATE POLICY {table}_read ON identity.{table} FOR SELECT TO utinix_api USING ({ORG})"
        )
        op.execute(
            f"CREATE POLICY {table}_write ON identity.{table} TO utinix_api "
            f"USING ({ORG} AND {DIRECTORY_WRITER}) WITH CHECK ({ORG} AND {DIRECTORY_WRITER})"
        )
    op.execute(
        "CREATE POLICY role_read ON identity.role_assignment FOR SELECT TO utinix_api "
        f"USING ({ORG})"
    )
    op.execute(
        "CREATE POLICY role_grant ON identity.role_assignment FOR INSERT TO utinix_api "
        f"WITH CHECK ({ORG} AND {GRANTER})"
    )
    op.execute(
        "CREATE POLICY role_revoke ON identity.role_assignment FOR DELETE TO utinix_api USING "
        f"({ORG} AND {ROLE_MANAGER})"
    )


def downgrade() -> None:
    op.execute("DROP SCHEMA identity CASCADE")
