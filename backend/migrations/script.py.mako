"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Every new column's comment starts with its privacy class (PUB ORG PER CPI RST AUD).
"""

from alembic import op

revision: str = ${repr(up_revision)}
down_revision: str | None = ${repr(down_revision)}


def upgrade() -> None:
    ${upgrades if upgrades else "op.execute('')"}


def downgrade() -> None:
    ${downgrades if downgrades else "op.execute('')"}
