"""curriculum.taxonomy_nodes (ltree, GiST) and track_exam_dates (06 §B.3).

Revision ID: b02_02
Revises: b02_01

A node's parent is in the same syllabus version and one level up; the service checks both, and
``CHECK (parent_id <> id)`` stops the trivial cycle (06 §B.2).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b02_02"
down_revision = "b02_01"
branch_labels = None
depends_on = None

S = "curriculum"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")


class Ltree(sa.types.UserDefinedType[str]):
    cache_ok = True

    def get_col_spec(self, **_kw: object) -> str:
        return "ltree"


def upgrade() -> None:
    op.create_table(
        "taxonomy_nodes",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "syllabus_version_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{S}.syllabus_versions.id"),
            nullable=False,
        ),
        sa.Column("parent_id", UUID(as_uuid=True), sa.ForeignKey(f"{S}.taxonomy_nodes.id")),
        sa.Column("level_code", sa.Text, nullable=False),
        sa.Column("depth", sa.SmallInteger, nullable=False),
        sa.Column("path", Ltree(), nullable=False),
        sa.Column("stable_key", sa.Text, nullable=False),
        sa.Column("name_bn", sa.Text, nullable=False),
        sa.Column("name_en", sa.Text, nullable=False),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column("icon", sa.Text),
        sa.Column("is_free", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("marks_weight", sa.Numeric(5, 2)),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("depth BETWEEN 1 AND 10", name="depth"),
        sa.CheckConstraint("stable_key ~ '^[a-z0-9_.-]+$'", name="stable_key"),
        sa.CheckConstraint("parent_id <> id", name="parent_not_self"),
        sa.UniqueConstraint("syllabus_version_id", "stable_key"),
        schema=S,
    )
    op.create_index("ix_taxonomy_nodes_path", "taxonomy_nodes", ["path"], schema=S,
                    postgresql_using="gist")  # fmt: skip
    op.create_index("ix_taxonomy_nodes_parent_id_sort", "taxonomy_nodes", ["parent_id", "sort"],
                    schema=S)  # fmt: skip
    op.create_index("ix_taxonomy_nodes_syllabus_version_id_level_code", "taxonomy_nodes",
                    ["syllabus_version_id", "level_code"], schema=S)  # fmt: skip
    op.create_table(
        "track_exam_dates",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("track_id", UUID(as_uuid=True), sa.ForeignKey(f"{S}.tracks.id"), nullable=False),
        sa.Column("exam_year", sa.SmallInteger, nullable=False),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("source_url", sa.Text),
        sa.Column("is_confirmed", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.UniqueConstraint("track_id", "exam_year"),
        schema=S,
    )


def downgrade() -> None:
    op.drop_table("track_exam_dates", schema=S)
    op.drop_table("taxonomy_nodes", schema=S)
