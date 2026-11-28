"""platform.search_documents: lexical, trigram, Banglish and maths search (06 §B.4, 01 §4.1).

Revision ID: b02_12
Revises: b02_10

One row per (entity, language). ``b02_11`` (error reports, step 9) comes after this revision
in the chain although it is numbered first; the numbers follow 06 §B.6, the chain the build
order. The ``embedding`` column and its HNSW index arrive in B4.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID

revision = "b02_12"
down_revision = "b02_10"
branch_labels = None
depends_on = None

S = "platform"
T = "search_documents"


def _uuids(name: str) -> sa.Column[object]:
    return sa.Column(name, ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}")


def upgrade() -> None:
    op.create_table(
        T,
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("entity_type", sa.Text, nullable=False, server_default="question_version"),
        sa.Column("entity_id", UUID(as_uuid=True), nullable=False),
        sa.Column("question_id", UUID(as_uuid=True), sa.ForeignKey("qbank.questions.id")),
        sa.Column("question_version_id", UUID(as_uuid=True),
                  sa.ForeignKey("qbank.question_versions.id")),
        sa.Column("lang", sa.Text, nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True)),
        _uuids("syllabus_version_ids"), _uuids("node_ids"),
        sa.Column("question_type", sa.Text), sa.Column("difficulty", sa.SmallInteger),
        sa.Column("source_kind", sa.Text), sa.Column("source_year", sa.SmallInteger),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        sa.Column("tsv", TSVECTOR, nullable=False),
        sa.Column("folded_text", sa.Text, nullable=False),
        sa.Column("banglish_text", sa.Text, nullable=False),
        sa.Column("math_tokens", ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("embedding_model", sa.Text),
        sa.Column("metadata", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint("entity_type IN ('question_version', 'concept_note', 'paper')",
                           name="entity_type"),
        sa.CheckConstraint("lang IN ('bn', 'en')", name="lang"),
        sa.CheckConstraint("status IN ('active', 'retired')", name="status"),
        sa.UniqueConstraint("entity_type", "entity_id", "lang",
                            name="uq_search_documents_entity_type_entity_id_lang"),
        schema=S,
    )  # fmt: skip
    for column in ("tsv", "node_ids", "syllabus_version_ids", "math_tokens"):
        op.create_index(f"ix_{T}_{column}", T, [column], postgresql_using="gin", schema=S)
    for column in ("folded_text", "banglish_text"):
        op.create_index(f"ix_{T}_{column}_trgm", T, [column], postgresql_using="gin",
                        postgresql_ops={column: "gin_trgm_ops"}, schema=S)  # fmt: skip
    op.create_index(f"ix_{T}_tenant_id_status", T, ["tenant_id", "status"], schema=S)
    op.create_index(f"ix_{T}_question_id", T, ["question_id"], schema=S)


def downgrade() -> None:
    op.drop_table(T, schema=S)
