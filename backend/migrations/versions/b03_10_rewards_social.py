"""rewards.friend_codes, friend_links, board_flags, leaderboard_snapshots (GAM-03; 01 §3.13).

Revision ID: b03_10
Revises: b03_09

Tables only: the friends, flags and boards services arrive with the leaderboards (step 8).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "b03_10"
down_revision = "b03_09"
branch_labels = None
depends_on = None

S = "rewards"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")


def _user(name: str = "user_id", primary: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, UUID(as_uuid=True),
                     sa.ForeignKey("identity.users.id", ondelete="RESTRICT"), primary_key=primary)  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "friend_codes",
        _user(),
        sa.Column("code", sa.Text, nullable=False, unique=True),
        sa.Column("rotated_at", TSTZ, nullable=False, server_default=NOW),
        schema=S,
    )
    op.create_table(
        "friend_links",
        _user("user_a_id"),
        _user("user_b_id"),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("removed_at", TSTZ),
        sa.CheckConstraint("user_a_id < user_b_id", name="ordered"),
        schema=S,
    )
    op.create_index("ix_friend_links_b", "friend_links", ["user_b_id"], schema=S)
    op.create_table(
        "board_flags",
        _user(),
        sa.Column("flag_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("hidden_from_boards", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("reason", sa.Text),
        sa.Column("reviewed_by", UUID(as_uuid=True)),
        sa.Column("reviewed_at", TSTZ),
        sa.Column("last_flag_at", TSTZ),
        sa.Column("recent", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("flag_count >= 0", name="flag_count"),
        schema=S,
    )
    op.create_index("ix_board_flags_hidden", "board_flags", ["user_id"], schema=S,
                    postgresql_where=sa.text("hidden_from_boards"))  # fmt: skip
    op.create_table(
        "leaderboard_snapshots",
        sa.Column("board_key", sa.Text, primary_key=True),
        sa.Column("period_key", sa.Text, primary_key=True),
        sa.Column("closed_at", TSTZ, nullable=False),
        sa.Column("entries", JSONB, nullable=False),
        schema=S,
    )


def downgrade() -> None:
    for table in ("leaderboard_snapshots", "board_flags", "friend_links", "friend_codes"):
        op.drop_table(table, schema=S)
