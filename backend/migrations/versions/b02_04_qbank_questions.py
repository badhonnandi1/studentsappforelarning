"""qbank.questions, question_versions and qv_content (06 §B.3).

Revision ID: b02_04
Revises: b02_03

``questions.current_version_id`` is ``DEFERRABLE INITIALLY DEFERRED`` so a question and its first
version are created in one transaction. ``question_versions.concept_note_id`` gets its FK in
``b02_06`` with ``concept_notes``; the rights check and the immutability trigger are ``b02_09``.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

revision = "b02_04"
down_revision = "b02_03"
branch_labels = None
depends_on = None

S = "qbank"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
TYPES = ("cq", "essay", "fill_in", "matching", "mcq_multi_statement", "mcq_single",
         "mcq_stimulus", "numeric", "short", "true_false")  # fmt: skip
STATUSES = ("draft", "in_review", "verified", "published", "retired")
BLOOM = ("knowledge", "comprehension", "application", "higher_ability")
SOURCE_KINDS = (
    "board",
    "admission",
    "job",
    "school",
    "textbook_exercise",
    "model_test",
    "original",
)
PIPELINE = ("pending", "done", "failed")


def _in(column: str, values: tuple[str, ...]) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=column)


def _uuid(name: str, *fk: sa.ForeignKey) -> sa.Column[object]:
    return sa.Column(name, UUID(as_uuid=True), *fk)


def upgrade() -> None:
    op.create_table(
        "questions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("type", sa.Text, nullable=False),
        _uuid("tenant_id"),
        _uuid("family_id"),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("source_rights", sa.Text, nullable=False, server_default="unknown"),
        sa.Column("rights_note", sa.Text),
        _uuid("current_version_id"),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("identity.users.id"),
                  nullable=False),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        _in("type", TYPES),
        _in("status", STATUSES),
        _in("source_rights", ("own", "licensed", "public_board", "unknown")),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_questions_status", "questions", ["status"], schema=S)
    op.create_index("ix_questions_tenant_id", "questions", ["tenant_id"], schema=S,
                    postgresql_where=sa.text("tenant_id IS NOT NULL"))  # fmt: skip
    op.create_table(
        "question_versions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("question_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.questions.id", ondelete="RESTRICT"), nullable=False),
        _uuid("tenant_id"),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("answer_key", JSONB, nullable=False),
        sa.Column("marks", sa.Numeric(7, 2), nullable=False, server_default="1"),
        sa.Column("time_estimate_s", sa.Integer, nullable=False, server_default="60"),
        sa.Column("difficulty_author", sa.SmallInteger),
        sa.Column("difficulty_computed", sa.Numeric(4, 3)),
        sa.Column("bloom_level", sa.Text),
        sa.Column("source", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("source_board", sa.Text, sa.ForeignKey("curriculum.boards.code")),
        sa.Column("source_year", sa.SmallInteger),
        sa.Column("source_kind", sa.Text),
        sa.Column("tags", ARRAY(sa.Text), nullable=False,
                  server_default=sa.text("'{}'::text[]")),
        sa.Column("video_url", sa.Text),
        _uuid("concept_note_id"),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        _uuid("supersedes_id", sa.ForeignKey(f"{S}.question_versions.id")),
        sa.Column("authored_by", UUID(as_uuid=True), sa.ForeignKey("identity.users.id"),
                  nullable=False),
        sa.Column("verified_at", TSTZ),
        sa.Column("published_at", TSTZ),
        sa.Column("retired_at", TSTZ),
        sa.Column("render_status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("index_status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("version_no >= 1", name="version_no"),
        sa.CheckConstraint("marks > 0", name="marks"),
        sa.CheckConstraint("time_estimate_s BETWEEN 5 AND 7200", name="time_estimate_s"),
        sa.CheckConstraint("difficulty_author BETWEEN 1 AND 5", name="difficulty_author"),
        sa.CheckConstraint("video_url ~ '^https://'", name="video_url"),
        _in("bloom_level", BLOOM),
        _in("source_kind", SOURCE_KINDS),
        _in("status", STATUSES),
        _in("render_status", PIPELINE),
        _in("index_status", PIPELINE),
        sa.UniqueConstraint("question_id", "version_no"),
        schema=S,
    )  # fmt: skip
    qv = "question_versions"
    op.create_index("uq_question_versions_published", qv, ["question_id"], unique=True,
                    postgresql_where=sa.text("status = 'published'"), schema=S)  # fmt: skip
    op.create_index("ix_question_versions_selectable", qv,
                    ["status", "render_status", "index_status"], schema=S)  # fmt: skip
    op.create_index("ix_question_versions_tags", qv, ["tags"], postgresql_using="gin", schema=S)
    op.create_index("ix_question_versions_source_board_source_year", qv,
                    ["source_board", "source_year"], schema=S)  # fmt: skip
    op.execute(
        "ALTER TABLE qbank.questions ADD CONSTRAINT fk_questions_current_version_id "
        "FOREIGN KEY (current_version_id) REFERENCES qbank.question_versions (id) "
        "DEFERRABLE INITIALLY DEFERRED"
    )
    op.create_table(
        "qv_content",
        sa.Column("question_version_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.question_versions.id"), primary_key=True),
        sa.Column("lang", sa.Text, primary_key=True),
        _uuid("tenant_id"),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("options", JSONB),
        sa.Column("stimulus", sa.Text),
        sa.Column("explanation", sa.Text),
        sa.Column("rendered_html", sa.Text),
        sa.Column("rendered_options", JSONB),
        sa.Column("rendered_explanation", sa.Text),
        sa.Column("content_sha256", sa.LargeBinary, nullable=False),
        _in("lang", ("bn", "en")),
        schema=S,
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("qv_content", schema=S)
    op.drop_constraint("fk_questions_current_version_id", "questions", schema=S,
                       type_="foreignkey")  # fmt: skip
    op.drop_table("question_versions", schema=S)
    op.drop_table("questions", schema=S)
