"""Response shapes for products and entitlements (07 §D.4, 14: ``Money``)."""

from __future__ import annotations

from typing import Any

from app.modules.pay.internal.models import Entitlement, Product, ProductGrant
from app.shared.poisha import format_poisha


def money(amount: int, lang: str) -> dict[str, Any]:
    return {"amount_poisha": amount, "amount_display": format_poisha(amount, lang)}


def validity(product: Product) -> dict[str, Any]:
    if product.validity_kind == "days":
        return {"kind": "days", "days": product.validity_days}
    return {"kind": "until_exam", "track_id": str(product.until_exam_track_id)}


def grant_out(grant: ProductGrant) -> dict[str, Any]:
    return {
        "scope_type": grant.scope_type,
        "scope_id": None if grant.scope_id is None else str(grant.scope_id),
        "feature_code": grant.feature_code,
        "quota": grant.quota,
    }


def product_out(product: Product, grants: list[ProductGrant], lang: str = "bn") -> dict[str, Any]:
    return {
        "id": str(product.id),
        "code": product.code,
        "kind": product.kind,
        "name": product.name_bn if lang == "bn" else product.name_en,
        "name_bn": product.name_bn,
        "name_en": product.name_en,
        "price": money(product.price_poisha, lang),
        "validity": validity(product),
        "trial_days": product.trial_days,
        "status": product.status,
        "grants_summary": [grant_out(g) for g in grants],
    }


def entitlement_out(row: Entitlement, product: Product | None) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "product": None if product is None else {"id": str(product.id), "code": product.code,
                                                 "name_bn": product.name_bn,
                                                 "name_en": product.name_en},
        "source": row.source,
        "starts_at": row.starts_at.isoformat(),
        "ends_at": None if row.ends_at is None else row.ends_at.isoformat(),
        "status": row.status,
    }  # fmt: skip
