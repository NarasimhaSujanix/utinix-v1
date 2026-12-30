"""Employees read the knowledge collections whose audience includes one of their groups

The chat app's Knowledge section lists the collections a person may read, and each one's
published documents. Until now `utinix_api` could read collection, document and version rows
only with an admin or auditor role (0006). These three SELECT policies add the audience rule
that retrieval already applies to chunks (I-5): a session reads an active collection whose
`default_audience` overlaps the groups in its request context, that collection's documents,
and their effective versions. Drafts and superseded versions stay invisible to it.

The groups come only from Keystone's verified session through `ops.set_request_context` (I-2).
No groups in the context, no rows (fail closed). Each policy reads only the table above it
(version -> document -> collection), so they cannot recurse. Policies only: no columns, so no
privacy classes to add.

Revision number: chains from `0028_file_space`, the head on `main`; 0029 to 0032 are taken by
open pull requests (#606, #638, #699, #700).
"""

from __future__ import annotations

from alembic import op

revision: str = "0033_knowledge_readers"
down_revision: str | None = "0028_file_space"
branch_labels: str | None = None
depends_on: str | None = None

ORG = "org_id = (SELECT ops.current_org())"
AUDIENCE = (
    "c.org_id = (SELECT ops.current_org()) AND c.status = 'active' "
    "AND c.default_audience && (SELECT ops.current_groups())"
)

POLICIES = {
    "collection": (
        "collection_audience_read",
        f"{ORG} AND status = 'active' AND default_audience && (SELECT ops.current_groups())",
    ),
    "document": (
        "document_audience_read",
        f"{ORG} AND EXISTS (SELECT 1 FROM knowledge.collection c "  # noqa: S608 - constants
        f"WHERE c.id = collection_id AND {AUDIENCE})",
    ),
    "document_version": (
        "document_version_audience_read",
        f"{ORG} AND status = 'effective' AND EXISTS (SELECT 1 FROM knowledge.document d "  # noqa: S608 - constants
        f"JOIN knowledge.collection c ON c.id = d.collection_id "
        f"WHERE d.id = document_id AND {AUDIENCE})",
    ),
}


def upgrade() -> None:
    for table, (name, using) in POLICIES.items():
        op.execute(
            f"CREATE POLICY {name} ON knowledge.{table} FOR SELECT TO utinix_api USING ({using})"
        )


def downgrade() -> None:
    for table, (name, _) in POLICIES.items():
        op.execute(f"DROP POLICY {name} ON knowledge.{table}")
