"""A reply remembers that Shield flagged its question as abusive (#534)

Shield's word list keeps known insults out of titles and the model's history. An insult only the
harm model catches is known only while the answer runs, so the fact has to be stored.

It sits on the reply, not on the question: the question is stored before Shield has read it, and
messages are append-only (`utinix_api` holds no UPDATE). The reply is stored after. It is a fact
about the exchange, never the words or the reason (I-1), and only the chat's owner reads the row.

Adds only: existing replies read as not flagged. Chains from `0037_knowledge_suggestion`.
"""

from __future__ import annotations

from alembic import op

revision: str = "0038_question_flagged"
down_revision: str | None = "0037_knowledge_suggestion"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE conversation.message "
        "ADD COLUMN question_flagged boolean NOT NULL DEFAULT false, "
        "ADD CONSTRAINT message_flag_on_reply CHECK (role = 'assistant' OR NOT question_flagged)"
    )
    op.execute(
        "COMMENT ON COLUMN conversation.message.question_flagged IS "
        "'PER: Shield flagged the question this reply answers as abusive (#534)'"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE conversation.message DROP CONSTRAINT message_flag_on_reply, "
        "DROP COLUMN question_flagged"
    )
