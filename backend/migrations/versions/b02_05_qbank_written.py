"""qbank.cq_subparts and rubric_points (06 §B.3).

Revision ID: b02_05
Revises: b02_04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b02_05"
down_revision = "b02_04"
branch_labels = None
depends_on = None

S = "qbank"
BLOOM = "bloom_level IN ('knowledge', 'comprehension', 'application', 'higher_ability')"


def upgrade() -> None:
    op.create_table(
        "cq_subparts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("question_version_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.question_versions.id"), nullable=False),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("ordinal", sa.SmallInteger, nullable=False),
        sa.Column("marks", sa.Numeric(7, 2), nullable=False),
        sa.Column("bloom_level", sa.Text),
        sa.Column("prompt_bn", sa.Text, nullable=False),
        sa.Column("prompt_en", sa.Text),
        sa.Column("model_answer_bn", sa.Text),
        sa.Column("model_answer_en", sa.Text),
        sa.CheckConstraint("ordinal BETWEEN 1 AND 8", name="ordinal"),
        sa.CheckConstraint("marks > 0", name="marks"),
        sa.CheckConstraint(BLOOM, name="bloom_level"),
        sa.UniqueConstraint("question_version_id", "ordinal"),
        schema=S,
    )  # fmt: skip
    op.create_table(
        "rubric_points",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("subpart_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.cq_subparts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ordinal", sa.SmallInteger, nullable=False),
        sa.Column("description_bn", sa.Text, nullable=False),
        sa.Column("description_en", sa.Text),
        sa.Column("marks", sa.Numeric(7, 2), nullable=False),
        sa.Column("authored_by", UUID(as_uuid=True), sa.ForeignKey("identity.users.id"),
                  nullable=False),
        sa.CheckConstraint("marks > 0", name="marks"),
        sa.UniqueConstraint("subpart_id", "ordinal"),
        schema=S,
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("rubric_points", schema=S)
    op.drop_table("cq_subparts", schema=S)
