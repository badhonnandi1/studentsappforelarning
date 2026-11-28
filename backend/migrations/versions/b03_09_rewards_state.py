"""rewards.user_totals, daily_activity, streak_state, streak_days (GAM-01, GAM-02; 01 §3.13).

Revision ID: b03_09
Revises: b03_08

All four are derived from the ledger and the answers. ``streak_state.started_on`` (not in 01)
is the first counted day of the current run, which the freeze-grant key needs. The partial
index serves the 06:00 settlement job: only users with a run or an unsettled counted day.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b03_09"
down_revision = "b03_08"
branch_labels = None
depends_on = None

S = "rewards"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")


def _user(primary: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("user_id", UUID(as_uuid=True),
                     sa.ForeignKey("identity.users.id", ondelete="RESTRICT"), primary_key=primary)  # fmt: skip


def _int(name: str, default: str = "0") -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.Integer, nullable=False, server_default=default)


def upgrade() -> None:
    op.create_table(
        "user_totals", _user(),
        sa.Column("xp_total", sa.BigInteger, nullable=False, server_default="0"),
        _int("level", "1"), _int("daily_goal_xp", "50"),
        sa.Column("pending_goal_xp", sa.Integer), sa.Column("pending_goal_from", sa.Date),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("xp_total >= 0 AND level >= 1", name="totals"),
        sa.CheckConstraint("daily_goal_xp > 0 AND (pending_goal_xp IS NULL OR pending_goal_xp > 0)",
                           name="goal"),
        sa.CheckConstraint("(pending_goal_xp IS NULL) = (pending_goal_from IS NULL)",
                           name="pending_goal"),
        schema=S,
    )  # fmt: skip
    op.create_table(
        "daily_activity", _user(),
        sa.Column("dhaka_date", sa.Date, primary_key=True),
        _int("answers_count"), _int("exams_submitted"), _int("xp_from_answers"), _int("xp_total"),
        sa.Column("goal_xp", sa.Integer, nullable=False),
        sa.Column("goal_reached_at", TSTZ),
        sa.Column("rule_version", sa.Integer, nullable=False),
        sa.CheckConstraint("xp_from_answers >= 0", name="xp_from_answers"),
        sa.CheckConstraint("answers_count >= 0 AND exams_submitted >= 0 AND xp_total >= 0",
                           name="counts"),
        sa.CheckConstraint("goal_xp > 0", name="goal_xp"),
        schema=S,
    )  # fmt: skip
    op.create_table(
        "streak_state", _user(),
        _int("current_length"), _int("longest"),
        sa.Column("started_on", sa.Date), sa.Column("last_counted_date", sa.Date),
        sa.Column("last_settled_date", sa.Date, nullable=False),
        sa.Column("freezes_held", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("freezes_held BETWEEN 0 AND 2", name="freezes_held"),
        sa.CheckConstraint("current_length >= 0 AND longest >= current_length", name="length"),
        sa.CheckConstraint("(current_length = 0) = (started_on IS NULL)", name="started_on"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_streak_state_to_settle", "streak_state", ["user_id"], schema=S,
                    postgresql_where=sa.text("current_length > 0 OR "
                                             "last_counted_date > last_settled_date"))  # fmt: skip
    op.create_table(
        "streak_days",
        _user(),
        sa.Column("dhaka_date", sa.Date, primary_key=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("settled_at", TSTZ),
        sa.CheckConstraint("status IN ('counted', 'frozen', 'missed')", name="status"),
        sa.CheckConstraint("status = 'counted' OR settled_at IS NOT NULL", name="settled"),
        schema=S,
    )


def downgrade() -> None:
    for table in ("streak_days", "streak_state", "daily_activity", "user_totals"):
        op.drop_table(table, schema=S)
