"""Content and curriculum permissions, and the B2 role refinement (06 §B.3 ``b02_13``).

Revision ID: b02_13
Revises: b02_11

``b01_08`` already seeded every content and curriculum code and a default role map "until the
content builds refine it". This migration re-asserts the codes (idempotent: insert if missing)
and gives ``reviewer`` ``content.author``. Per the content workflow (system design v2, steps
4 and 9), the reviewer moves drafts to review and writes correction versions. Blind
verification still refuses a reviewer's own version (DB check), and publish refuses it in the
service. ``content.publish``, ``content.lead``, ``content.exam`` and ``curriculum`` stay
with ``super_admin`` until a role for them is agreed.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b02_13"
down_revision = "b02_11"
branch_labels = None
depends_on = None

PERMISSIONS = [
    ("content.read", "Read content in the CMS", "CMS"),
    ("content.author", "Author questions and content", "CMS"),
    ("content.verify", "Verify answer keys", "CMS"),
    ("content.publish", "Publish content", "CMS"),
    ("content.triage", "Triage content reports", "CMS"),
    ("content.lead", "Lead a content team", "CMS"),
    ("content.exam", "Prepare exam papers", "CMS"),
    ("curriculum", "Manage tracks, syllabi and taxonomy", "TAX"),
]
ADDED = [("reviewer", "content.author")]
LINK = "INSERT INTO identity.role_permissions (role_code, permission_code) VALUES (:r, :p) "


def upgrade() -> None:
    bind = op.get_bind()
    for code, description, module in PERMISSIONS:
        bind.execute(sa.text(
            "INSERT INTO identity.permissions (code, description, module) VALUES (:c, :d, :m) "
            "ON CONFLICT (code) DO NOTHING"), {"c": code, "d": description, "m": module})  # fmt: skip
        bind.execute(sa.text(LINK + "ON CONFLICT DO NOTHING"), {"r": "super_admin", "p": code})
    for role, permission in ADDED:
        bind.execute(sa.text(LINK + "ON CONFLICT DO NOTHING"), {"r": role, "p": permission})


def downgrade() -> None:
    bind = op.get_bind()
    for role, permission in ADDED:
        bind.execute(sa.text(
            "DELETE FROM identity.role_permissions WHERE role_code = :r AND permission_code = :p"
        ), {"r": role, "p": permission})  # fmt: skip
