"""practice sessions: practice_sessions, session_items (PRAC-01–04; 01 §4.9, 07 §B.2).

Revision ID: b03_03
Revises: b03_02

Every ``kind`` from 01 is allowed now, so later builds need no constraint swap. ``session_items``
has no secondary index: rescoring finds answers through ``attempt_answers`` (01 §4.9).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "b03_03"
down_revision = "b03_02"
branch_labels = None
depends_on = None

S = "practice"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
KINDS = ("lesson", "custom", "chapter", "textbook", "past_paper", "mistakes", "weak_topic",
         "similar", "review", "ai_quiz", "daily_mix", "diagnostic", "speed_drill")  # fmt: skip


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.create_table(
        "practice_sessions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True),
                  sa.ForeignKey("identity.users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("track_enrolment_id", UUID(as_uuid=True),
                  sa.ForeignKey("identity.track_enrolments.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("client_session_id", UUID(as_uuid=True), nullable=False),
        sa.Column("mode", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("filters", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("node_id", UUID(as_uuid=True),
                  sa.ForeignKey("curriculum.taxonomy_nodes.id", ondelete="RESTRICT")),
        sa.Column("paper_id", UUID(as_uuid=True),
                  sa.ForeignKey("qbank.papers.id", ondelete="RESTRICT")),
        sa.Column("time_limit_s", sa.Integer),
        sa.Column("negative_marking", sa.Numeric(4, 2), nullable=False, server_default="0"),
        sa.Column("status", sa.Text, nullable=False, server_default="open"),
        sa.Column("item_count", sa.SmallInteger, nullable=False),
        sa.Column("started_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("completed_at", TSTZ),
        sa.Column("summary", JSONB),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("mode IN ('learn', 'test')", name="mode"),
        sa.CheckConstraint(f"kind IN {_in(KINDS)}", name="kind"),
        sa.CheckConstraint("time_limit_s BETWEEN 60 AND 14400", name="time_limit_s"),
        sa.CheckConstraint("negative_marking >= 0 AND negative_marking <= 1",
                           name="negative_marking"),
        sa.CheckConstraint("status IN ('open', 'completed', 'abandoned')", name="status"),
        sa.CheckConstraint("item_count BETWEEN 1 AND 200", name="item_count"),
        sa.CheckConstraint("status <> 'completed' OR completed_at IS NOT NULL",
                           name="completed_at"),
        sa.UniqueConstraint("user_id", "client_session_id",
                            name="uq_practice_sessions_user_client"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_practice_sessions_user_started", "practice_sessions",
                    ["user_id", sa.text("started_at DESC")], schema=S)  # fmt: skip
    op.create_index("ix_practice_sessions_user_open", "practice_sessions", ["user_id"],
                    postgresql_where=sa.text("status = 'open'"), schema=S)  # fmt: skip
    op.create_table(
        "session_items",
        sa.Column("session_id", UUID(as_uuid=True),
                  sa.ForeignKey("practice.practice_sessions.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("position", sa.SmallInteger, primary_key=True),
        sa.Column("question_id", UUID(as_uuid=True),
                  sa.ForeignKey("qbank.questions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("question_version_id", UUID(as_uuid=True),
                  sa.ForeignKey("qbank.question_versions.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.CheckConstraint("position >= 1", name="position"),
        schema=S,
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("session_items", schema=S)
    op.drop_table("practice_sessions", schema=S)
