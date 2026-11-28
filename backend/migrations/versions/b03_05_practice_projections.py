"""practice.score_adjustments and practice.mistake_entries (CMS-04a, PRAC-05; 01 §3.9).

Revision ID: b03_05
Revises: b03_04

An adjustment is how a key correction changes an immutable answer; projections read the
answer with its latest adjustment. The notebook row is a projection recomputed from answers,
never a counter. Both soft-reference ``attempt_answers`` (no FK into a partitioned table).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b03_05"
down_revision = "b03_04"
branch_labels = None
depends_on = None

S = "practice"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")


def _fk(target: str) -> sa.ForeignKey:
    return sa.ForeignKey(target, ondelete="RESTRICT")


def upgrade() -> None:
    op.create_table(
        "score_adjustments",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), _fk("identity.users.id"), nullable=False),
        sa.Column("answer_id", UUID(as_uuid=True), nullable=False),
        sa.Column("correction_id", UUID(as_uuid=True), nullable=False),
        sa.Column("old_is_correct", sa.Boolean),
        sa.Column("new_is_correct", sa.Boolean),
        sa.Column("old_marks", sa.Numeric(7, 2), nullable=False),
        sa.Column("new_marks", sa.Numeric(7, 2), nullable=False),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.UniqueConstraint("user_id", "answer_id", "correction_id",
                            name="uq_score_adjustments_user_answer_correction"),
        schema=S,
    )  # fmt: skip
    op.create_index(
        "ix_score_adjustments_user_answer_created",
        "score_adjustments",
        ["user_id", "answer_id", sa.text("created_at DESC")],
        schema=S,
    )
    op.create_index("ix_score_adjustments_correction_id", "score_adjustments",
                    ["correction_id"], schema=S)  # fmt: skip
    op.create_table(
        "mistake_entries",
        sa.Column("user_id", UUID(as_uuid=True), _fk("identity.users.id"), primary_key=True),
        sa.Column("question_id", UUID(as_uuid=True), _fk("qbank.questions.id"),
                  primary_key=True),
        sa.Column("subject_node_id", UUID(as_uuid=True), _fk("curriculum.taxonomy_nodes.id"),
                  nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="open"),
        sa.Column("first_wrong_at", TSTZ, nullable=False),
        sa.Column("last_answer_at", TSTZ, nullable=False),
        sa.Column("consecutive_correct", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("cleared_at", TSTZ),
        sa.Column("projection_version", sa.SmallInteger, nullable=False, server_default="1"),
        sa.CheckConstraint("status IN ('open', 'cleared')", name="status"),
        sa.CheckConstraint("consecutive_correct >= 0", name="consecutive_correct"),
        sa.CheckConstraint("(status = 'cleared') = (cleared_at IS NOT NULL)", name="cleared_at"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_mistake_entries_user_open", "mistake_entries",
                    ["user_id", "subject_node_id", sa.text("last_answer_at DESC")], schema=S,
                    postgresql_where=sa.text("status = 'open'"))  # fmt: skip


def downgrade() -> None:
    op.drop_table("mistake_entries", schema=S)
    op.drop_table("score_adjustments", schema=S)
