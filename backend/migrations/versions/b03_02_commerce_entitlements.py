"""commerce.entitlements and entitlement_events (PAY-02; 01 §3.14).

Revision ID: b03_02
Revises: b03_01

Access is the union of a user's active entitlements. A trial can be taken once per product
(partial unique index). Every grant, revoke and shortening writes an ``entitlement_events`` row.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "b03_02"
down_revision = "b03_01"
branch_labels = None
depends_on = None

S = "commerce"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
SOURCES = ("payment", "coupon", "admin", "institution_seat", "trial", "scholarship", "referral",
           "reward_store", "family_plan")  # fmt: skip


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    users = "identity.users.id"
    op.create_table(
        "entitlements",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey(users, ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("beneficiary_user_id", UUID(as_uuid=True),
                  sa.ForeignKey(users, ondelete="RESTRICT")),
        sa.Column("product_id", UUID(as_uuid=True),
                  sa.ForeignKey("commerce.products.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("source_ref", sa.Text),
        sa.Column("starts_at", TSTZ, nullable=False),
        sa.Column("ends_at", TSTZ),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint(f"source IN {_in(SOURCES)}", name="source"),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="status"),
        sa.CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="ends_at"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_entitlements_user_status_ends", "entitlements",
                    ["user_id", "status", "ends_at"], schema=S)  # fmt: skip
    op.create_index("ix_entitlements_product_id", "entitlements", ["product_id"], schema=S)
    op.create_index("ix_entitlements_beneficiary_user_id", "entitlements",
                    ["beneficiary_user_id"], schema=S)  # fmt: skip
    op.create_index("uq_entitlements_trial", "entitlements", ["user_id", "product_id"],
                    unique=True, postgresql_where=sa.text("source = 'trial'"),
                    schema=S)  # fmt: skip
    op.create_table(
        "entitlement_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("entitlement_id", UUID(as_uuid=True),
                  sa.ForeignKey("commerce.entitlements.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("actor_id", UUID(as_uuid=True), sa.ForeignKey(users, ondelete="RESTRICT")),
        sa.Column("before", JSONB),
        sa.Column("after", JSONB),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("kind IN ('granted', 'revoked', 'shortened')", name="kind"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_entitlement_events_entitlement_id", "entitlement_events",
                    ["entitlement_id"], schema=S)  # fmt: skip
    op.create_index("ix_entitlement_events_actor_id", "entitlement_events", ["actor_id"], schema=S)


def downgrade() -> None:
    op.drop_table("entitlement_events", schema=S)
    op.drop_table("entitlements", schema=S)
