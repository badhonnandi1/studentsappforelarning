"""commerce catalogue: products, product_grants, quota_policies (PAY-01, PAY-02; 01 §3.14).

Revision ID: b03_01
Revises: b02_13

Seeds the v1 quota policies (07 §B.3, v2 §4.6, to be revised under D2). A NULL ``limit_value``
means unlimited. The free plan is the absence of a paid entitlement, so it has policies and no
product. The seeded paid product is a ``draft`` at price 0: its price waits for D2, and an admin
activates it.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "b03_01"
down_revision = "b02_13"
branch_labels = None
depends_on = None

S = "commerce"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
PREMIUM_ID = "01900000-0000-7000-8000-00000000b301"
QUOTAS = (  # (feature, period, free limit, paid limit); None is unlimited
    ("questions", "dhaka_day", 50, None),
    ("ai_messages", "dhaka_day", 10, 100),
    ("photo_solves", "dhaka_day", 2, 20),
    ("live_exams", "dhaka_week", 1, None),
)
SCOPES = "('all', 'track', 'syllabus_version', 'node', 'exam', 'exam_series', 'feature')"


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.Text, nullable=False, unique=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("name_bn", sa.Text, nullable=False),
        sa.Column("name_en", sa.Text, nullable=False),
        sa.Column("price_poisha", sa.BigInteger, nullable=False),
        sa.Column("validity_kind", sa.Text, nullable=False),
        sa.Column("validity_days", sa.Integer),
        sa.Column("until_exam_track_id", UUID(as_uuid=True),
                  sa.ForeignKey("curriculum.tracks.id", ondelete="RESTRICT")),
        sa.Column("trial_days", sa.Integer),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("play_product_id", sa.Text),
        sa.Column("apple_product_id", sa.Text),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("kind IN ('plan', 'pass', 'pack')", name="kind"),
        sa.CheckConstraint("price_poisha >= 0", name="price_poisha"),
        sa.CheckConstraint("status IN ('draft', 'active', 'archived')", name="status"),
        sa.CheckConstraint("validity_kind IN ('days', 'until_exam')", name="validity_kind"),
        sa.CheckConstraint(
            "(validity_kind = 'days' AND validity_days > 0 AND until_exam_track_id IS NULL) OR "
            "(validity_kind = 'until_exam' AND validity_days IS NULL "
            "AND until_exam_track_id IS NOT NULL)", name="validity"),
        sa.CheckConstraint("trial_days IS NULL OR trial_days BETWEEN 1 AND 60", name="trial_days"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_products_until_exam_track_id", "products", ["until_exam_track_id"],
                    schema=S)  # fmt: skip
    op.create_table(
        "product_grants",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("product_id", UUID(as_uuid=True),
                  sa.ForeignKey("commerce.products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope_type", sa.Text, nullable=False),
        sa.Column("scope_id", UUID(as_uuid=True)),
        sa.Column("feature_code", sa.Text),
        sa.Column("quota", JSONB),
        sa.CheckConstraint(f"scope_type IN {SCOPES}", name="scope_type"),
        sa.CheckConstraint("(scope_type = 'feature') = (feature_code IS NOT NULL)",
                           name="feature_code"),
        sa.CheckConstraint("(scope_type IN ('all', 'feature')) = (scope_id IS NULL)",
                           name="scope_id"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_product_grants_product_id", "product_grants", ["product_id"], schema=S)
    op.create_index("ix_product_grants_scope", "product_grants", ["scope_type", "scope_id"],
                    schema=S)  # fmt: skip
    op.create_table(
        "quota_policies",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("plan_code", sa.Text, nullable=False),
        sa.Column("feature", sa.Text, nullable=False),
        sa.Column("limit_value", sa.Integer),
        sa.Column("period", sa.Text, nullable=False),
        sa.Column("effective_from", sa.Date, nullable=False),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("plan_code IN ('free', 'paid')", name="plan_code"),
        sa.CheckConstraint(
            "feature IN ('questions', 'ai_messages', 'photo_solves', 'live_exams')",
            name="feature"),
        sa.CheckConstraint("limit_value IS NULL OR limit_value >= 0", name="limit_value"),
        sa.CheckConstraint("period IN ('dhaka_day', 'dhaka_week')", name="period"),
        sa.UniqueConstraint("plan_code", "feature", "effective_from",
                            name="uq_quota_policies_plan_feature_from"),
        schema=S,
    )  # fmt: skip
    _seed()


def _seed() -> None:
    for i, (feature, period, free, paid) in enumerate(QUOTAS):
        for plan, limit in (("free", free), ("paid", paid)):
            op.execute(sa.text(
                "INSERT INTO commerce.quota_policies (id, plan_code, feature, limit_value, period,"
                " effective_from) VALUES (CAST(:id AS uuid), :plan, :feature, :limit, :period,"
                " '2026-01-01')"
            ).bindparams(id=f"01900000-0000-7000-8000-0000000b31{i}{int(plan == 'paid')}",
                         plan=plan, feature=feature, limit=limit, period=period))  # fmt: skip
    op.execute(
        sa.text(
            "INSERT INTO commerce.products (id, code, kind, name_bn, name_en, price_poisha,"
            " validity_kind, validity_days, trial_days, status) VALUES (CAST(:id AS uuid),"
            " 'premium', 'plan', 'প্রিমিয়াম', 'Premium', 0, 'days', 30, 7, 'draft')"
        ).bindparams(id=PREMIUM_ID)
    )
    grants: list[tuple[str, str | None]] = [("all", None), *(("feature", f) for f, *_ in QUOTAS)]
    for i, (scope, code) in enumerate(grants):
        op.execute(sa.text(
            "INSERT INTO commerce.product_grants (id, product_id, scope_type, feature_code)"
            " VALUES (CAST(:id AS uuid), CAST(:pid AS uuid), :scope, :feature)"
        ).bindparams(id=f"01900000-0000-7000-8000-0000000b320{i}", pid=PREMIUM_ID,
                     scope=scope, feature=code))  # fmt: skip


def downgrade() -> None:
    op.drop_table("quota_policies", schema=S)
    op.drop_table("product_grants", schema=S)
    op.drop_table("products", schema=S)
