"""qbank.papers, paper_items and paper_tracks (06 §B.3).

Revision ID: b02_07
Revises: b02_06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b02_07"
down_revision = "b02_06"
branch_labels = None
depends_on = None

S = "qbank"
PAPER = f"{S}.papers.id"


def upgrade() -> None:
    op.create_table(
        "papers",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("board_code", sa.Text, sa.ForeignKey("curriculum.boards.code")),
        sa.Column("year", sa.SmallInteger, nullable=False),
        sa.Column("unit", sa.Text),
        sa.Column("exam_name", sa.Text),
        sa.Column("title_bn", sa.Text, nullable=False),
        sa.Column("title_en", sa.Text, nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True)),
        sa.Column("total_marks", sa.Numeric(7, 2), nullable=False),
        sa.Column("duration_min", sa.Integer, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint("kind IN ('board', 'admission', 'job', 'school', 'model_test')",
                           name="kind"),
        sa.CheckConstraint("status IN ('draft', 'published', 'retired')", name="status"),
        sa.CheckConstraint("duration_min BETWEEN 1 AND 600", name="duration_min"),
        sa.CheckConstraint("total_marks > 0", name="total_marks"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_papers_kind_board_code_year_unit", "papers",
                    ["kind", "board_code", "year", "unit"], schema=S)  # fmt: skip
    op.create_index("ix_papers_tenant_id_status", "papers", ["tenant_id", "status"], schema=S)
    op.create_table(
        "paper_items",
        sa.Column("paper_id", UUID(as_uuid=True), sa.ForeignKey(PAPER, ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("position", sa.SmallInteger, primary_key=True),
        sa.Column("question_version_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.question_versions.id"), nullable=False),
        sa.Column("section_label", sa.Text),
        sa.CheckConstraint("position >= 1", name="position"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_paper_items_question_version_id", "paper_items", ["question_version_id"],
                    schema=S)  # fmt: skip
    op.create_table(
        "paper_tracks",
        sa.Column("paper_id", UUID(as_uuid=True), sa.ForeignKey(PAPER, ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("track_id", UUID(as_uuid=True), sa.ForeignKey("curriculum.tracks.id"),
                  primary_key=True),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_paper_tracks_track_id", "paper_tracks", ["track_id"], schema=S)


def downgrade() -> None:
    op.drop_table("paper_tracks", schema=S)
    op.drop_table("paper_items", schema=S)
    op.drop_table("papers", schema=S)
