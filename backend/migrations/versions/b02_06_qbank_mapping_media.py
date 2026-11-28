"""qbank.question_node_map, question_media and concept_notes (06 §B.3).

Revision ID: b02_06
Revises: b02_05

Also adds the ``question_versions.concept_note_id`` FK now that ``concept_notes`` exists.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b02_06"
down_revision = "b02_05"
branch_labels = None
depends_on = None

S = "qbank"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
NODE = "curriculum.taxonomy_nodes.id"
MIMES = "'image/png', 'image/jpeg', 'image/webp', 'image/svg+xml', 'audio/mpeg', 'audio/ogg'"
NOTE_FK = "fk_question_versions_concept_note_id"


def upgrade() -> None:
    op.create_table(
        "question_node_map",
        sa.Column("question_id", UUID(as_uuid=True), sa.ForeignKey(f"{S}.questions.id"),
                  primary_key=True),
        sa.Column("node_id", UUID(as_uuid=True), sa.ForeignKey(NODE), primary_key=True),
        sa.Column("is_primary", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_question_node_map_node_id_question_id", "question_node_map",
                    ["node_id", "question_id"], schema=S)  # fmt: skip
    op.create_table(
        "question_media",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("question_version_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.question_versions.id"), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("storage_key", sa.Text, nullable=False),
        sa.Column("mime", sa.Text, nullable=False),
        sa.Column("bytes", sa.Integer, nullable=False),
        sa.Column("width", sa.Integer),
        sa.Column("height", sa.Integer),
        sa.Column("alt_text_bn", sa.Text),
        sa.Column("alt_text_en", sa.Text),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("kind IN ('image', 'svg', 'audio')", name="kind"),
        sa.CheckConstraint(f"mime IN ({MIMES})", name="mime"),
        sa.CheckConstraint("bytes BETWEEN 1 AND 5242880", name="bytes"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_question_media_question_version_id", "question_media",
                    ["question_version_id"], schema=S)  # fmt: skip
    op.create_table(
        "concept_notes",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("node_id", UUID(as_uuid=True), sa.ForeignKey(NODE), nullable=False),
        sa.Column("kind", sa.Text, nullable=False, server_default="concept"),
        sa.Column("title_bn", sa.Text, nullable=False),
        sa.Column("title_en", sa.Text),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("rendered_html", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("tenant_id", UUID(as_uuid=True)),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("identity.users.id"),
                  nullable=False),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("kind IN ('concept', 'cheat_sheet', 'formula_sheet')", name="kind"),
        sa.CheckConstraint("status IN ('draft', 'in_review', 'published', 'retired')",
                           name="status"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_concept_notes_node_id_kind_status", "concept_notes",
                    ["node_id", "kind", "status"], schema=S)  # fmt: skip
    op.create_foreign_key(NOTE_FK, "question_versions", "concept_notes", ["concept_note_id"],
                          ["id"], source_schema=S, referent_schema=S)  # fmt: skip


def downgrade() -> None:
    op.drop_constraint(NOTE_FK, "question_versions", schema=S, type_="foreignkey")
    op.drop_table("concept_notes", schema=S)
    op.drop_table("question_media", schema=S)
    op.drop_table("question_node_map", schema=S)
