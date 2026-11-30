"""rewards.reward_rules (seed v1) and rewards.reward_transactions, HASH (user_id) x 64
(GAM-01, GAM-02; 01 §3.13, 07 §C.6).

Revision ID: b03_08
Revises: b03_07

The ledger is append-only: ``app_rw`` has SELECT and INSERT only, and a correction is a new row
with ``reverses_id``. No outgoing FKs (01 §1.1, the ``attempt_answers`` exception). Keys are
built only by ``gam/contracts/reward_keys.py`` and are unique per user.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

from migrations.helpers.partitions import hash_partitions_sql

revision = "b03_08"
down_revision = "b03_07"
branch_labels = None
depends_on = None

S = "rewards"
PARENT = "rewards.reward_transactions"
MODULUS = 64
TSTZ = sa.DateTime(timezone=True)
RULES_V1 = {
    "xp": {"answer_attempted": 2, "answer_correct": 3, "mistake_cleared": 5,
           "session_completed": 10, "session_min_answers": 5, "daily_goal": 10,
           "mock_submitted": 20, "live_exam_submitted": 30, "key_correction": 3},
    "limits": {"answer_xp_daily_cap": 300, "repeat_window_hours": 24},
    "rapid_guess": {"fraction_of_estimate": 0.15, "min_seconds": 3},
    "daily_goal_options": [20, 50, 100, 150], "daily_goal_default": 50,
    "streak": {"min_answers": 5, "min_exams": 1, "freeze_every_days": 7, "max_freezes": 2,
               "settle_hour_dhaka": 6, "effective_window_hours": 6},
    "levels": {"formula": "50*n*(n-1)"},
    "boards": {"week_start": "saturday", "top_n": 100, "neighbours": 5, "auto_hide_flags_7d": 20},
}  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "reward_rules",
        sa.Column("version", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("effective_from", TSTZ, nullable=False, unique=True),
        sa.Column("rules", JSONB, nullable=False),
        sa.Column("created_by", UUID(as_uuid=True)),
        sa.Column("created_at", TSTZ, nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("version > 0", name="version"),
        schema=S,
    )
    rules = sa.table("reward_rules", sa.column("version", sa.Integer),
                     sa.column("effective_from", TSTZ), sa.column("rules", JSONB), schema=S)  # fmt: skip
    op.execute(rules.insert().values(version=1, effective_from=sa.text("'2000-01-01T00:00:00Z'"),
                                     rules=RULES_V1))  # fmt: skip
    op.create_table(
        "reward_transactions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("track_enrolment_id", UUID(as_uuid=True)),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("amount", sa.Integer, nullable=False),
        sa.Column("reason_code", sa.Text, nullable=False),
        sa.Column("source_type", sa.Text, nullable=False),
        sa.Column("source_id", UUID(as_uuid=True)),
        sa.Column("source_event_id", UUID(as_uuid=True)),
        sa.Column("idempotency_key", sa.Text, nullable=False),
        sa.Column("rule_version", sa.Integer, nullable=False),
        sa.Column("effective_dhaka_date", sa.Date, nullable=False),
        sa.Column("recorded_at", TSTZ, nullable=False),
        sa.Column("reverses_id", UUID(as_uuid=True)),
        sa.CheckConstraint("kind IN ('xp', 'freeze', 'badge', 'coins')", name="kind"),
        sa.CheckConstraint("amount <> 0", name="amount"),
        sa.CheckConstraint("reverses_id IS NULL OR amount < 0", name="reverses"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_reward_transactions_key"),
        schema=S,
        postgresql_partition_by="HASH (user_id)",
    )
    for statement in hash_partitions_sql(PARENT, MODULUS):
        op.execute(statement)
    op.create_index("ix_reward_transactions_recorded", "reward_transactions", ["recorded_at"],
                    schema=S)  # fmt: skip
    op.create_index("ix_reward_transactions_user_day", "reward_transactions",
                    ["user_id", "effective_dhaka_date"], schema=S)  # fmt: skip
    children = ", ".join(f"{PARENT}_p{r:02d}" for r in range(MODULUS))
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {PARENT}, {children} FROM app_rw")


def downgrade() -> None:
    op.drop_table("reward_transactions", schema=S)
    op.drop_table("reward_rules", schema=S)
