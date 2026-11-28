"""notify.notifications and notify.deliveries (monthly, 3 ahead), push_tokens, preferences
(PLAN-02; 01 §3.4), with inbox templates for the streak, correction and generic notices.

Revision ID: b03_11
Revises: b03_10

An inbox template's first line is the title and the rest is the body.
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import BYTEA, JSONB, UUID

from migrations.helpers.partitions import create_partitions_sql

revision = "b03_11"
down_revision = "b03_10"
branch_labels = None
depends_on = None

S = "notify"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
CATEGORIES = ("'streak', 'exam', 'result', 'correction', 'payment', 'content', 'system', "
              "'social', 'guardian', 'teacher'")  # fmt: skip
DELIVERY = "'pending', 'sent', 'failed', 'suppressed_quiet_hours', 'token_invalid'"
TEMPLATES = [
    ("gam.streak_at_risk", "bn", "আপনার {days} দিনের ধারাবাহিকতা ঝুঁকিতে\n"
     "আজ কয়েকটি প্রশ্ন অনুশীলন করে ধারাবাহিকতা ধরে রাখুন।"),
    ("gam.streak_at_risk", "en", "Your {days}-day streak is at risk\n"
     "Practise a few questions today to keep it going."),
    ("prac.correction", "bn", "একটি প্রশ্নের উত্তর সংশোধন করা হয়েছে\n"
     "সংশোধনের পর আপনার {count}টি উত্তরের ফল বদলেছে।"),
    ("prac.correction", "en", "An answer key was corrected\n"
     "The result of {count} of your answers changed."),
    ("plan.generic", "bn", "{title}\n{body}"),
    ("plan.generic", "en", "{title}\n{body}"),
]  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_on", sa.Date, primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.Text, nullable=False),
        sa.Column("template_code", sa.Text, nullable=False),
        sa.Column("title_bn", sa.Text, nullable=False),
        sa.Column("title_en", sa.Text, nullable=False),
        sa.Column("body_bn", sa.Text, nullable=False),
        sa.Column("body_en", sa.Text, nullable=False),
        sa.Column("deep_link", sa.Text),
        sa.Column("data", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("source_event_id", UUID(as_uuid=True)),
        sa.Column("is_critical", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("read_at", TSTZ),
        sa.Column("expires_at", TSTZ),
        sa.CheckConstraint(f"category IN ({CATEGORIES})", name="category"),
        sa.CheckConstraint("deep_link ~ '^app://'", name="deep_link"),
        schema=S,
        postgresql_partition_by="RANGE (created_on)",
    )
    op.create_index("ix_notifications_user", "notifications", ["user_id", sa.text("created_at DESC")],
                    schema=S)  # fmt: skip
    op.create_index("ix_notifications_unread", "notifications", ["user_id"], schema=S,
                    postgresql_where=sa.text("read_at IS NULL"))  # fmt: skip
    op.execute(create_partitions_sql("notify.notifications", "month", 3))
    op.create_table(
        "deliveries",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_on", sa.Date, primary_key=True),
        sa.Column("notification_id", UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("push_token_id", UUID(as_uuid=True)),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("attempts", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("provider_ref", sa.Text),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("sent_at", TSTZ),
        sa.Column("error", sa.Text),
        sa.CheckConstraint(
            "channel IN ('push', 'sms', 'whatsapp', 'telegram', 'email')", name="channel"
        ),
        sa.CheckConstraint(f"status IN ({DELIVERY})", name="status"),
        schema=S,
        postgresql_partition_by="RANGE (created_on)",
    )
    op.create_index("ix_deliveries_notification", "deliveries", ["notification_id"], schema=S)
    op.create_index("ix_deliveries_pending", "deliveries", ["status", "created_at"], schema=S,
                    postgresql_where=sa.text("status = 'pending'"))  # fmt: skip
    op.execute(create_partitions_sql("notify.deliveries", "month", 3))
    op.create_table(
        "push_tokens",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id", UUID(as_uuid=True), sa.ForeignKey("identity.users.id"), nullable=False
        ),
        sa.Column("device_session_id", UUID(as_uuid=True)),
        sa.Column("platform", sa.Text, nullable=False),
        sa.Column("token_enc", BYTEA, nullable=False),
        sa.Column("token_hash", BYTEA, nullable=False, unique=True),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("last_used_at", TSTZ),
        sa.Column("invalidated_at", TSTZ),
        sa.CheckConstraint("platform IN ('fcm', 'apns')", name="platform"),
        schema=S,
    )
    op.create_index("ix_push_tokens_live", "push_tokens", ["user_id"], schema=S,
                    postgresql_where=sa.text("invalidated_at IS NULL"))  # fmt: skip
    op.create_table(
        "preferences",
        sa.Column(
            "user_id", UUID(as_uuid=True), sa.ForeignKey("identity.users.id"), primary_key=True
        ),
        sa.Column("push_enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("quiet_start", sa.Time, nullable=False, server_default="22:00"),
        sa.Column("quiet_end", sa.Time, nullable=False, server_default="07:00"),
        sa.Column("categories", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("usual_study_hour", sa.SmallInteger),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("usual_study_hour BETWEEN 0 AND 23", name="usual_study_hour"),
        schema=S,
    )
    op.create_index("ix_preferences_study_hour", "preferences", ["usual_study_hour"], schema=S,
                    postgresql_where=sa.text("usual_study_hour IS NOT NULL"))  # fmt: skip
    templates = sa.table("templates", sa.column("code", sa.Text), sa.column("lang", sa.Text),
                         sa.column("channel", sa.Text), sa.column("body", sa.Text),
                         sa.column("updated_at", TSTZ), schema=S)  # fmt: skip
    seeded = datetime(2026, 11, 1, tzinfo=UTC)
    op.bulk_insert(templates, [{"code": c, "lang": lang, "channel": "inbox", "body": b,
                                "updated_at": seeded} for c, lang, b in TEMPLATES])  # fmt: skip


def downgrade() -> None:
    codes = ", ".join(f"'{c}'" for c in sorted({c for c, _, _ in TEMPLATES}))
    op.execute(f"DELETE FROM notify.templates WHERE channel = 'inbox' AND code IN ({codes})")
    op.drop_table("preferences", schema=S)
    op.drop_table("push_tokens", schema=S)
    op.drop_table("deliveries", schema=S)
    op.drop_table("notifications", schema=S)
