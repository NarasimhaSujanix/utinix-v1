"""Per-tool policy for connector tools: `integration.tool_policy` (#268, for Conduit's gate #170)

Every connector tool has a policy: `always` (the model may call it), `ask` (the person confirms
first), `blocked` (the person turned it off) or `blockedByAdmin` (an admin turned it off for the
whole organisation). One table holds both layers:

- a person's own setting: `owner_user_id` is that person, policy `always`, `ask` or `blocked`;
- an organisation-wide block: `owner_user_id` NULL, policy `blockedByAdmin`, set by a platform
  or security admin. It is the only org-wide value, so a person can never override it.

Conduit reads the *effective* policy (Vault's `ToolPolicyStore.policy`): a disabled connector or
an org-wide block gives `blockedByAdmin`; otherwise the person's own setting; nothing set gives
no policy, and the gate denies (fail closed).

**Who sees what (RLS).** Only the row's own organisation. Inside it, everyone sees the org-wide
blocks; a person sees and changes only their own settings (admins included: an admin's role
lets them block a tool for everyone, not read anyone's preferences). Workers see the org-wide
blocks only, since they act for no person.
"""

from __future__ import annotations

from alembic import op

revision: str = "0018_tool_policy"
down_revision: str | None = "0017_integration"
branch_labels: str | None = None
depends_on: str | None = None

ORG = "org_id = (SELECT ops.current_org())"
ADMIN = "((SELECT ops.has_role('platform_admin')) OR (SELECT ops.has_role('security_admin')))"
MINE = "owner_user_id = (SELECT ops.current_user_id())"
BY_ME = "set_by = (SELECT ops.current_user_id())"
TOOL_KEY = "^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$"

UPGRADE = f"""
CREATE TABLE integration.tool_policy (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL REFERENCES identity.org (id),
    connector_id uuid NOT NULL,
    tool text NOT NULL CHECK (tool ~ '{TOOL_KEY}'),
    owner_user_id uuid,
    policy text NOT NULL CHECK (policy IN ('always', 'ask', 'blocked', 'blockedByAdmin')),
    set_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (org_id, connector_id) REFERENCES integration.connector (org_id, id)
        ON DELETE CASCADE,
    FOREIGN KEY (org_id, owner_user_id) REFERENCES identity.app_user (org_id, id)
        ON DELETE CASCADE,
    -- Org-wide rows are admin blocks and nothing else; a person's row is never an admin block.
    CHECK ((owner_user_id IS NULL) = (policy = 'blockedByAdmin'))
);
CREATE UNIQUE INDEX tool_policy_one ON integration.tool_policy
    (org_id, connector_id, tool, owner_user_id) NULLS NOT DISTINCT;
CREATE INDEX tool_policy_by_owner ON integration.tool_policy (org_id, owner_user_id);
CREATE TRIGGER tool_policy_updated_at BEFORE UPDATE ON integration.tool_policy
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();

ALTER TABLE integration.tool_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE integration.tool_policy FORCE ROW LEVEL SECURITY;

GRANT SELECT, INSERT, DELETE, UPDATE (policy, set_by) ON integration.tool_policy TO utinix_api;
GRANT SELECT ON integration.tool_policy TO utinix_worker;

CREATE POLICY tool_policy_read ON integration.tool_policy FOR SELECT TO utinix_api, utinix_worker
    USING ({ORG} AND (owner_user_id IS NULL OR {MINE}));
CREATE POLICY tool_policy_add_mine ON integration.tool_policy FOR INSERT TO utinix_api
    WITH CHECK ({ORG} AND {MINE} AND {BY_ME});
CREATE POLICY tool_policy_add_block ON integration.tool_policy FOR INSERT TO utinix_api
    WITH CHECK ({ORG} AND owner_user_id IS NULL AND {ADMIN} AND {BY_ME});
CREATE POLICY tool_policy_change_mine ON integration.tool_policy FOR UPDATE TO utinix_api
    USING ({ORG} AND {MINE}) WITH CHECK ({ORG} AND {MINE} AND {BY_ME});
CREATE POLICY tool_policy_remove_mine ON integration.tool_policy FOR DELETE TO utinix_api
    USING ({ORG} AND {MINE});
CREATE POLICY tool_policy_remove_block ON integration.tool_policy FOR DELETE TO utinix_api
    USING ({ORG} AND owner_user_id IS NULL AND {ADMIN});
"""

COMMENTS: dict[str, str] = {
    "id": "ORG: setting id",
    "org_id": "ORG: owning organisation",
    "connector_id": "ORG: which connector the tool belongs to",
    "tool": "ORG: key of the tool in the connector, e.g. search_files",
    "owner_user_id": "ORG: whose own setting this is; NULL for an org-wide admin block",
    "policy": "ORG: always, ask or blocked (a person); blockedByAdmin (org-wide)",
    "set_by": "ORG: user who made this setting",
    "created_at": "ORG: when it was first set",
    "updated_at": "ORG: last change",
}


def upgrade() -> None:
    op.execute(UPGRADE)
    for column, comment in COMMENTS.items():
        op.execute(f"COMMENT ON COLUMN integration.tool_policy.{column} IS '{comment}'")


def downgrade() -> None:
    op.execute("DROP TABLE integration.tool_policy")
