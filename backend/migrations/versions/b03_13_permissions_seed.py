"""Build 3 staff permissions (07 §B.2 ``b03_13``): board review, reward rules, the PAY
catalogue and message templates.

Revision ID: b03_13
Revises: b03_12

The codes are granted to ``super_admin`` only, as B2 did for codes without an agreed role
(``b02_13``). Giving ``gam.review`` or ``plan.templates`` to ``ops_admin`` waits for that
decision (BUILD_03_DECISIONS_7.md, step 14).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b03_13"
down_revision = "b03_12"
branch_labels = None
depends_on = None

PERMISSIONS = [
    ("gam.review", "Review anti-abuse flags and hide users on leaderboards", "GAM"),
    ("gam.rules", "Publish reward rules and rebuild leaderboards", "GAM"),
    ("pay.catalogue", "Manage products and quota policies", "PAY"),
    ("plan.templates", "Manage notification templates", "PLAN"),
]
LINK = "INSERT INTO identity.role_permissions (role_code, permission_code) VALUES (:r, :p) "


def upgrade() -> None:
    bind = op.get_bind()
    for code, description, module in PERMISSIONS:
        bind.execute(sa.text(
            "INSERT INTO identity.permissions (code, description, module) VALUES (:c, :d, :m) "
            "ON CONFLICT (code) DO NOTHING"), {"c": code, "d": description, "m": module})  # fmt: skip
        bind.execute(sa.text(LINK + "ON CONFLICT DO NOTHING"), {"r": "super_admin", "p": code})


def downgrade() -> None:
    bind = op.get_bind()
    for code, _, _ in PERMISSIONS:
        bind.execute(sa.text("DELETE FROM identity.role_permissions WHERE permission_code = :c"),
                     {"c": code})  # fmt: skip
        bind.execute(sa.text("DELETE FROM identity.permissions WHERE code = :c"), {"c": code})
