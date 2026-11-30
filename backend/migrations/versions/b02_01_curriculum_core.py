"""curriculum.boards (seeded), tracks, track_levels, syllabus_versions (06 §B.3).

Revision ID: b02_01
Revises: b01_12

``tracks.bilingual_required`` is the accepted 06 addition. ``syllabus_versions.updated_at`` is
bumped on every tree change so the tree cache key and ETag change with it (06 §C.6).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b02_01"
down_revision = "b01_12"
branch_labels = None
depends_on = None

S = "curriculum"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
BOARDS = (
    ("dhaka", "ঢাকা", "Dhaka", "general"),
    ("rajshahi", "রাজশাহী", "Rajshahi", "general"),
    ("cumilla", "কুমিল্লা", "Cumilla", "general"),
    ("jashore", "যশোর", "Jashore", "general"),
    ("chattogram", "চট্টগ্রাম", "Chattogram", "general"),
    ("barishal", "বরিশাল", "Barishal", "general"),
    ("sylhet", "সিলেট", "Sylhet", "general"),
    ("dinajpur", "দিনাজপুর", "Dinajpur", "general"),
    ("mymensingh", "ময়মনসিংহ", "Mymensingh", "general"),
    ("madrasah", "মাদ্রাসা", "Madrasah", "madrasah"),
    ("technical", "কারিগরি", "Technical", "technical"),
)


def _in(column: str, *values: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=column)


def upgrade() -> None:
    boards = op.create_table(
        "boards",
        sa.Column("code", sa.Text, primary_key=True),
        sa.Column("name_bn", sa.Text, nullable=False),
        sa.Column("name_en", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        _in("kind", "general", "madrasah", "technical"),
        schema=S,
    )
    op.bulk_insert(boards, [dict(zip(("code", "name_bn", "name_en", "kind"), b, strict=True))
                            for b in BOARDS])  # fmt: skip
    op.create_table(
        "tracks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.Text, nullable=False, unique=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("name_bn", sa.Text, nullable=False),
        sa.Column("name_en", sa.Text, nullable=False),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column("icon", sa.Text),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("bilingual_required", sa.Boolean, nullable=False, server_default=sa.false()),
        _in("kind", "academic", "admission", "job", "madrasah", "technical"),
        sa.CheckConstraint("code ~ '^[a-z0-9][a-z0-9-]{2,39}$'", name="code"),
        schema=S,
    )
    op.create_table(
        "track_levels",
        sa.Column(
            "track_id", UUID(as_uuid=True), sa.ForeignKey(f"{S}.tracks.id"), primary_key=True
        ),
        sa.Column("depth", sa.SmallInteger, primary_key=True),
        sa.Column("level_code", sa.Text, nullable=False),
        sa.Column("name_bn", sa.Text, nullable=False),
        sa.Column("name_en", sa.Text, nullable=False),
        sa.CheckConstraint("depth BETWEEN 1 AND 10", name="depth"),
        sa.UniqueConstraint("track_id", "level_code"),
        schema=S,
    )
    op.create_table(
        "syllabus_versions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("track_id", UUID(as_uuid=True), sa.ForeignKey(f"{S}.tracks.id"), nullable=False),
        sa.Column("year", sa.SmallInteger, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("copied_from_id", UUID(as_uuid=True), sa.ForeignKey(f"{S}.syllabus_versions.id")),
        sa.Column("published_at", TSTZ),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("year BETWEEN 2020 AND 2045", name="year"),
        _in("status", "draft", "active", "retired"),
        sa.UniqueConstraint("track_id", "year"),
        schema=S,
    )


def downgrade() -> None:
    for table in ("syllabus_versions", "track_levels", "tracks", "boards"):
        op.drop_table(table, schema=S)
