"""PAY (commerce): catalogue, entitlements and quotas. Public API of the module (07 §C.3).

Other modules ask for access only through these functions. ``grant``, ``revoke`` and
``shorten`` run in the caller's transaction; call ``invalidate_access`` after commit.
"""

from __future__ import annotations

from typing import Any

from app.modules.pay.contracts.access import (
    AccessDecision,
    AccessScope,
    QuotaFeature,
    QuotaStatus,
)
from app.modules.pay.internal.services.access import (
    AccessSummary,
    allowed_nodes,
    check_entitlement,
    get_access_summary,
    offers_for_track,
)
from app.modules.pay.internal.services.access import invalidate as invalidate_access
from app.modules.pay.internal.services.grants import grant, revoke, shorten
from app.modules.pay.internal.services.quotas import (
    Recounter,
    consume_quota,
    quota_status,
    refund_quota,
    register_recounter,
)

CODE = "PAY"
SCHEMA = "commerce"

__all__ = [
    "CODE",
    "SCHEMA",
    "AccessDecision",
    "AccessScope",
    "AccessSummary",
    "QuotaFeature",
    "QuotaStatus",
    "Recounter",
    "allowed_nodes",
    "check_entitlement",
    "consume_quota",
    "get_access_summary",
    "grant",
    "invalidate_access",
    "offers_for_track",
    "quota_status",
    "refund_quota",
    "register_recounter",
    "revoke",
    "routers",
    "shorten",
]


def routers() -> list[Any]:
    from app.modules.pay.internal.routes import admin_catalogue, catalogue

    return [catalogue.router, admin_catalogue.router]
