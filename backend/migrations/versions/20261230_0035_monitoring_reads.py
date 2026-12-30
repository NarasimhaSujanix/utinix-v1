"""conversation: usage totals and feedback review for Monitoring & audit (AD-MO-01, #324)

Chats, messages and ratings are visible only to the person who wrote them. The admin console needs
two things from them, and gets each through a function that checks the caller's role itself (I-5):

- **Usage:** counts per day, department and assistant. Never text.
  A department with fewer than 5 people asking is not shown on its own: small ones are added up
  as "Other departments", with the next smallest if they are still under 5 together, so that
  the total minus the rows shown gives nobody away.
- **Feedback:** thumbs-down with the masked comment, for a platform admin, or for the owner of the
  assistant it is about. The review is closed here; changing the rating opens it again.

The functions run as `utinix_monitor_guard`, which may read only the columns they use: message
text is not one of them.
"""

from __future__ import annotations

from alembic import op

revision: str = "0035_monitoring_reads"
down_revision: str | None = "0032_directory_sync"
branch_labels: str | None = None
depends_on: str | None = None

GUARD = "utinix_monitor_guard"
OPS = "ops.current_org(), ops.current_user_id(), ops.current_roles(), ops.has_role(text)"
# Every role with view-dashboards (utinix.keystone.access): totals only.
MAY_COUNT = (
    "(SELECT ops.current_roles()) && ARRAY['platform_admin', 'security_admin', "
    "'assistant_owner', 'knowledge_owner', 'budget_owner', 'auditor']"
)
MIN_PEOPLE = 5  # the smallest department shown on its own
# A chat with no assistant has no owner to review it, so only a platform admin sees its ratings.
MAY_REVIEW = (
    "((SELECT ops.has_role('platform_admin')) OR ((SELECT ops.has_role('assistant_owner')) "
    "AND a.owner_user_id = (SELECT ops.current_user_id())))"
)
RATED = """conversation.feedback f
    JOIN conversation.message m ON m.id = f.message_id AND m.created_at = f.message_created_at
    JOIN conversation.chat c ON c.id = m.chat_id
    LEFT JOIN assistant.assistant a ON a.org_id = f.org_id AND a.id = c.assistant_id"""

UPGRADE = f"""
ALTER TABLE conversation.feedback
    ADD COLUMN closed_at timestamptz,
    ADD COLUMN closed_by uuid,
    ADD CONSTRAINT feedback_closed CHECK ((closed_at IS NULL) = (closed_by IS NULL));
COMMENT ON COLUMN conversation.feedback.closed_at IS 'AUD: when its review was closed';
COMMENT ON COLUMN conversation.feedback.closed_by IS 'AUD: admin who closed the review';
CREATE INDEX feedback_open ON conversation.feedback (org_id, created_at DESC)
    WHERE rating = 'down' AND closed_at IS NULL;
-- Carries every column the counts read, so they never load the text of a month of questions.
CREATE INDEX message_questions ON conversation.message (org_id, created_at)
    INCLUDE (user_id, chat_id, role) WHERE role = 'user';

CREATE FUNCTION conversation.reopen_feedback() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.closed_at := NULL;
    NEW.closed_by := NULL;
    RETURN NEW;
END $$;
CREATE TRIGGER feedback_reopen BEFORE UPDATE OF rating, reason, comment ON conversation.feedback
    FOR EACH ROW WHEN ((OLD.rating, OLD.reason, OLD.comment)
        IS DISTINCT FROM (NEW.rating, NEW.reason, NEW.comment))
    EXECUTE FUNCTION conversation.reopen_feedback();

CREATE FUNCTION conversation.usage_totals(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (questions bigint, people bigint, weekly_people bigint, staff bigint,
               up bigint, down bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT q.questions, q.people,
        (SELECT count(DISTINCT m.user_id) FROM conversation.message m
          JOIN identity.app_user u ON u.org_id = m.org_id AND u.id = m.user_id
           AND u.status = 'active'
          WHERE m.org_id = (SELECT ops.current_org()) AND m.role = 'user'
            AND m.created_at >= p_until - interval '7 days' AND m.created_at < p_until),
        (SELECT count(*) FROM identity.app_user u
          WHERE u.org_id = (SELECT ops.current_org()) AND u.status = 'active'),
        r.up, r.down
    FROM (SELECT count(*) AS questions, count(DISTINCT m.user_id) AS people
            FROM conversation.message m
           WHERE m.org_id = (SELECT ops.current_org()) AND m.role = 'user'
             AND m.created_at >= p_since AND m.created_at < p_until) q,
         (SELECT count(*) FILTER (WHERE f.rating = 'up') AS up,
                 count(*) FILTER (WHERE f.rating = 'down') AS down
            FROM conversation.feedback f WHERE f.org_id = (SELECT ops.current_org())
             AND f.message_created_at >= p_since AND f.message_created_at < p_until) r
    WHERE {MAY_COUNT}
$$;

CREATE FUNCTION conversation.usage_by(p_by text, p_since timestamptz, p_until timestamptz)
RETURNS TABLE (key text, name text, questions bigint, people bigint, up bigint, down bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    WITH fact AS (
        SELECT m.org_id, m.chat_id, m.user_id, m.created_at, NULL::text AS rating
        FROM conversation.message m
        WHERE m.org_id = (SELECT ops.current_org()) AND m.role = 'user'
          AND m.created_at >= p_since AND m.created_at < p_until
        UNION ALL
        SELECT m.org_id, m.chat_id, m.user_id, m.created_at, f.rating
        FROM conversation.feedback f
        JOIN conversation.message m ON m.id = f.message_id AND m.created_at = f.message_created_at
        WHERE f.org_id = (SELECT ops.current_org())
          AND f.message_created_at >= p_since AND f.message_created_at < p_until
    ), named AS (
        SELECT CASE p_by
                 WHEN 'day' THEN to_char(x.created_at AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM-DD')
                 WHEN 'department' THEN d.id::text
                 WHEN 'assistant' THEN a.id::text END AS key,
               CASE p_by WHEN 'department' THEN d.name WHEN 'assistant' THEN a.name END AS name,
               x.user_id, x.rating
        FROM fact x
        LEFT JOIN identity.app_user u ON p_by = 'department'
             AND u.org_id = x.org_id AND u.id = x.user_id
        LEFT JOIN identity.department d ON d.org_id = u.org_id AND d.id = u.department_id
        LEFT JOIN conversation.chat c ON p_by = 'assistant' AND c.id = x.chat_id
        LEFT JOIN assistant.assistant a ON a.org_id = x.org_id AND a.id = c.assistant_id
    ), counted AS (
        SELECT n.key, n.name, count(*) FILTER (WHERE n.rating IS NULL) AS questions,
               count(DISTINCT n.user_id) FILTER (WHERE n.rating IS NULL) AS people,
               count(*) FILTER (WHERE n.rating = 'up') AS up,
               count(*) FILTER (WHERE n.rating = 'down') AS down
        FROM named n WHERE {MAY_COUNT}
        GROUP BY n.key, n.name
    ), sized AS (  -- smallest first; the sum is the people in all the rows before this one
        SELECT g.*, p_by = 'department' AND (g.people < {MIN_PEOPLE} OR sum(g.people) OVER (
                   ORDER BY g.people, g.key
                   ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) < {MIN_PEOPLE}) AS small
        FROM counted g
    )
    SELECT s.key, s.name, s.questions, s.people, s.up, s.down
    FROM sized s WHERE s.small IS NOT TRUE
    UNION ALL
    SELECT 'other', 'Other departments', sum(s.questions)::bigint, sum(s.people)::bigint,
           sum(s.up)::bigint, sum(s.down)::bigint
    FROM sized s WHERE s.small HAVING sum(s.people) >= {MIN_PEOPLE}
$$;

CREATE FUNCTION conversation.feedback_totals(p_since timestamptz)
RETURNS TABLE (up bigint, down bigint, open bigint, median_close_seconds double precision)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT count(*) FILTER (WHERE f.rating = 'up' AND f.created_at >= p_since),
           count(*) FILTER (WHERE f.rating = 'down' AND f.created_at >= p_since),
           count(*) FILTER (WHERE f.rating = 'down' AND f.closed_at IS NULL),
           percentile_cont(0.5) WITHIN GROUP (
               ORDER BY extract(epoch FROM f.closed_at - f.created_at))
               FILTER (WHERE f.closed_at >= p_since)
    FROM {RATED}
    WHERE f.org_id = ops.current_org() AND {MAY_REVIEW}
$$;

-- Everything still open, oldest reviews included, then what was closed since p_since.
CREATE FUNCTION conversation.feedback_reviews(p_since timestamptz, p_limit integer)
RETURNS TABLE (message_id uuid, assistant text, reason text, comment text, person text,
               created_at timestamptz, closed_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT f.message_id, a.name, f.reason, f.comment, u.display_name, f.created_at, f.closed_at
    FROM {RATED}
    LEFT JOIN identity.app_user u ON u.org_id = f.org_id AND u.id = f.user_id
    WHERE f.org_id = ops.current_org() AND {MAY_REVIEW} AND f.rating = 'down'
      AND (f.closed_at IS NULL OR f.closed_at >= p_since)
    ORDER BY (f.closed_at IS NULL) DESC, f.created_at DESC, f.message_id
    LIMIT least(greatest(p_limit, 1), 200)
$$;

-- 'closed' now, 'already' closed before, or NULL: none, or not the caller's to close.
CREATE FUNCTION conversation.close_feedback(p_message uuid) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE v_closed timestamptz;
BEGIN
    SELECT f.closed_at INTO v_closed FROM {RATED}
    WHERE f.message_id = p_message AND f.org_id = ops.current_org() AND f.rating = 'down'
      AND {MAY_REVIEW} FOR UPDATE OF f;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF v_closed IS NOT NULL THEN RETURN 'already'; END IF;
    UPDATE conversation.feedback f SET closed_at = now(), closed_by = ops.current_user_id()
     WHERE f.message_id = p_message AND f.org_id = ops.current_org();
    RETURN 'closed';
END $$;

GRANT USAGE ON SCHEMA ops, conversation, identity, assistant TO {GUARD};
GRANT EXECUTE ON FUNCTION {OPS} TO {GUARD};
GRANT SELECT (id, org_id, chat_id, user_id, role, created_at) ON conversation.message TO {GUARD};
GRANT SELECT (id, org_id, assistant_id) ON conversation.chat TO {GUARD};
GRANT SELECT, UPDATE (closed_at, closed_by) ON conversation.feedback TO {GUARD};
GRANT SELECT (id, org_id, display_name, department_id, status) ON identity.app_user TO {GUARD};
GRANT SELECT (id, org_id, name) ON identity.department TO {GUARD};
GRANT SELECT (id, org_id, name, owner_user_id) ON assistant.assistant TO {GUARD};
CREATE POLICY message_monitor ON conversation.message FOR SELECT TO {GUARD} USING (true);
CREATE POLICY chat_monitor ON conversation.chat FOR SELECT TO {GUARD} USING (true);
CREATE POLICY feedback_monitor ON conversation.feedback TO {GUARD} USING (true);
CREATE POLICY app_user_monitor ON identity.app_user FOR SELECT TO {GUARD} USING (true);
CREATE POLICY department_monitor ON identity.department FOR SELECT TO {GUARD} USING (true);
CREATE POLICY assistant_monitor ON assistant.assistant FOR SELECT TO {GUARD} USING (true);
"""  # noqa: S608 - only module constants are interpolated

FUNCTIONS = (
    "conversation.usage_totals(timestamptz, timestamptz)",
    "conversation.usage_by(text, timestamptz, timestamptz)",
    "conversation.feedback_totals(timestamptz)",
    "conversation.feedback_reviews(timestamptz, integer)",
    "conversation.close_feedback(uuid)",
)
POLICIES = {
    "message_monitor": "conversation.message",
    "chat_monitor": "conversation.chat",
    "feedback_monitor": "conversation.feedback",
    "app_user_monitor": "identity.app_user",
    "department_monitor": "identity.department",
    "assistant_monitor": "assistant.assistant",
}


def upgrade() -> None:
    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{GUARD}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {GUARD} NOLOGIN; END IF; END $$"
    )
    op.execute(UPGRADE)
    for function in FUNCTIONS:
        op.execute(f"ALTER FUNCTION {function} OWNER TO {GUARD}")
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO utinix_api")


def downgrade() -> None:
    for function in FUNCTIONS:
        op.execute(f"DROP FUNCTION {function}")
    for policy, table in POLICIES.items():
        op.execute(f"DROP POLICY {policy} ON {table}")
        op.execute(f"REVOKE ALL ON {table} FROM {GUARD}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION {OPS} FROM {GUARD}")
    op.execute(f"REVOKE USAGE ON SCHEMA ops, conversation, identity, assistant FROM {GUARD}")
    op.execute("DROP TRIGGER feedback_reopen ON conversation.feedback")
    op.execute("DROP FUNCTION conversation.reopen_feedback()")
    op.execute("DROP INDEX conversation.message_questions, conversation.feedback_open")
    op.execute("ALTER TABLE conversation.feedback DROP COLUMN closed_at, DROP COLUMN closed_by")
