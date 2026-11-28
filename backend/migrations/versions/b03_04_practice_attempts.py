"""practice.attempt_answers: every scored answer, HASH (user_id), 64 partitions (PRAC-02; 01 §3.9).

Revision ID: b03_04
Revises: b03_03

No outgoing FKs (01 §1.1, R-14): the answer service validates the version through QB and takes
the user and enrolment from the actor. Rows are immutable once scored, so ``app_rw`` keeps
SELECT, INSERT and UPDATE (the one-time self-mark) but not DELETE. ``context`` lists every
mode up to Build 9 now so later builds need no constraint swap.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

from migrations.helpers.partitions import hash_partitions_sql

revision = "b03_04"
down_revision = "b03_03"
branch_labels = None
depends_on = None

S = "practice"
PARENT = "practice.attempt_answers"
MODULUS = 64
TSTZ = sa.DateTime(timezone=True)
CONTEXTS = ("practice_learn", "practice_test", "written_self", "exam_live", "exam_practice",
            "exam_reattempt", "duel")  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "attempt_answers",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("track_enrolment_id", UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", UUID(as_uuid=True)),
        sa.Column("exam_attempt_id", UUID(as_uuid=True)),
        sa.Column("context", sa.Text, nullable=False),
        sa.Column("question_id", UUID(as_uuid=True), nullable=False),
        sa.Column("question_version_id", UUID(as_uuid=True), nullable=False),
        sa.Column("lang", sa.Text, nullable=False),
        sa.Column("response", JSONB, nullable=False),
        sa.Column("is_correct", sa.Boolean),
        sa.Column("marks_awarded", sa.Numeric(7, 2), nullable=False, server_default="0"),
        sa.Column("time_spent_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("answered_at", TSTZ, nullable=False),
        sa.Column("received_at", TSTZ, nullable=False, server_default=sa.text("now()")),
        sa.Column("effective_at", TSTZ, nullable=False),
        sa.Column("effective_dhaka_date", sa.Date, nullable=False),
        sa.Column("effective_source", sa.Text, nullable=False),
        sa.Column("clock_evidence", JSONB),
        sa.Column("scoring_source", sa.Text, nullable=False, server_default="auto"),
        sa.Column("flags", sa.SmallInteger, nullable=False, server_default="0"),
        sa.CheckConstraint("num_nonnulls(session_id, exam_attempt_id) <= 1", name="one_parent"),
        sa.CheckConstraint("context IN (" + ", ".join(f"'{c}'" for c in CONTEXTS) + ")",
                           name="context"),
        sa.CheckConstraint("lang IN ('bn', 'en')", name="lang"),
        sa.CheckConstraint("time_spent_ms BETWEEN 0 AND 86400000", name="time_spent_ms"),
        sa.CheckConstraint("effective_source IN ('device', 'receipt')", name="effective_source"),
        sa.CheckConstraint("scoring_source IN ('auto', 'self', 'teacher', 'ai_estimate')",
                           name="scoring_source"),
        sa.CheckConstraint("flags >= 0", name="flags"),
        schema=S,
        postgresql_partition_by="HASH (user_id)",
    )  # fmt: skip
    for statement in hash_partitions_sql(PARENT, MODULUS):
        op.execute(statement)
    op.create_index(
        "ix_attempt_answers_user_question_eff",
        "attempt_answers",
        ["user_id", "question_id", sa.text("effective_at DESC")],
        schema=S,
    )
    op.create_index("ix_attempt_answers_qv", "attempt_answers", ["question_version_id"], schema=S)
    op.create_index(
        "ix_attempt_answers_user_session",
        "attempt_answers",
        ["user_id", "session_id"],
        schema=S,
        postgresql_where=sa.text("session_id IS NOT NULL"),
    )
    op.create_index(
        "ix_attempt_answers_exam_attempt",
        "attempt_answers",
        ["exam_attempt_id"],
        schema=S,
        postgresql_where=sa.text("exam_attempt_id IS NOT NULL"),
    )
    op.create_index(
        "ix_attempt_answers_user_day",
        "attempt_answers",
        ["user_id", "effective_dhaka_date"],
        schema=S,
    )
    op.create_index("ix_attempt_answers_received_brin", "attempt_answers", ["received_at"],
                    schema=S, postgresql_using="brin")  # fmt: skip
    children = ", ".join(f"{PARENT}_p{r:02d}" for r in range(MODULUS))
    op.execute(f"REVOKE DELETE, TRUNCATE ON {PARENT}, {children} FROM app_rw")


def downgrade() -> None:
    op.drop_table("attempt_answers", schema=S)  # drops every partition
