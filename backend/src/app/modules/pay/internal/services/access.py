"""``check_entitlement`` and ``get_access_summary`` (PAY-02, 07 §C.3).

A node is open when it or an ancestor is free in TAX, or when an active entitlement's product
grants ``all``, the node's track, its syllabus version, or the node or an ancestor. Exams and
exam series are open under ``all`` or their own id. Features are granted only by name.

The user's grants are cached in Redis for 30 s. The cache is dropped after a grant commits and
again when ``entitlement.changed`` is consumed. If Redis is down the grants are read from
Postgres.
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from collections.abc import Collection
from datetime import datetime
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_json, get_redis, set_json
from app.modules import nfr, tax
from app.modules.pay.contracts.access import AccessDecision, AccessScope, PlanCode
from app.modules.pay.contracts.events import ENTITLEMENT_CHANGED
from app.modules.pay.internal.repositories import catalogue, entitlements

log = logging.getLogger(__name__)
TTL_S: Final = 30
CONSUMER: Final = "pay.access_cache"


class AccessSummary(BaseModel):
    """What the user's active entitlements grant, for filtering many items at once."""

    model_config = ConfigDict(frozen=True)

    plan_code: PlanCode
    all_content: bool
    scopes: frozenset[tuple[str, uuid.UUID]]  # (scope_type, scope_id)
    features: frozenset[str]

    def covers(self, scope_type: str, *ids: uuid.UUID | None) -> bool:
        return self.all_content or any((scope_type, i) in self.scopes for i in ids if i)


def _key(user_id: uuid.UUID) -> str:
    return f"pay:grants:{user_id}"


async def _load(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    rows = await entitlements.active_for_user(session, user_id, now)
    grants = await catalogue.grants_by_product(session, list({r.product_id for r in rows}))
    flat = [g for r in rows for g in grants.get(r.product_id, [])]
    return {
        "entitled": bool(rows),
        "grants": [[g.scope_type, str(g.scope_id) if g.scope_id else None, g.feature_code]
                   for g in flat],
    }  # fmt: skip


async def get_access_summary(
    session: AsyncSession, user_id: uuid.UUID, now: datetime
) -> AccessSummary:
    data: dict[str, Any] | None = None
    try:
        data = await get_json(_key(user_id))
    except RedisError:
        log.warning("pay_access_cache_unavailable")
    if data is None:
        data = await _load(session, user_id, now)
        with contextlib.suppress(RedisError):
            await set_json(_key(user_id), data, TTL_S)
    grants = data["grants"]
    return AccessSummary(
        plan_code="paid" if data["entitled"] else "free",
        all_content=any(t == "all" for t, _, _ in grants),
        scopes=frozenset((t, uuid.UUID(i)) for t, i, _ in grants if i),
        features=frozenset(f for t, _, f in grants if t == "feature"),
    )


async def invalidate(user_id: uuid.UUID) -> None:
    try:
        await get_redis().delete(_key(user_id))
    except RedisError:
        log.warning("pay_access_cache_unavailable")


async def check_entitlement(
    session: AsyncSession, user_id: uuid.UUID, scope: AccessScope, now: datetime
) -> AccessDecision:
    summary = await get_access_summary(session, user_id, now)
    allowed, free = await _decide(session, summary, scope)
    reason: Literal["free", "entitled", "not_entitled"] = (
        "free" if free else "entitled" if allowed else "not_entitled"
    )
    return AccessDecision(allowed=allowed, reason=reason, plan_code=summary.plan_code)


async def _decide(
    session: AsyncSession, summary: AccessSummary, scope: AccessScope
) -> tuple[bool, bool]:
    """(allowed, because free)."""
    if scope.type == "feature":
        return scope.feature in summary.features, False
    if scope.id is None:
        return False, False
    if scope.type in ("exam", "exam_series", "track"):
        return summary.covers(scope.type, scope.id), False
    if scope.type == "syllabus_version":
        version = await tax.get_syllabus_version(session, scope.id)
        if version is None:
            return False, False
        ok = summary.covers("syllabus_version", version.id) or summary.covers(
            "track", version.track_id)  # fmt: skip
        return ok, False
    node = await tax.get_node(session, scope.id)
    if node is None:
        return False, False
    chain = [*(await tax.get_ancestors(session, [node.id])).get(node.id, []), node]
    if any(n.is_free for n in chain):
        return True, True
    if summary.covers("node", *(n.id for n in chain)) or summary.covers(
        "syllabus_version", node.syllabus_version_id
    ):
        return True, False
    version = await tax.get_syllabus_version(session, node.syllabus_version_id)
    return version is not None and summary.covers("track", version.track_id), False


async def allowed_nodes(
    session: AsyncSession, user_id: uuid.UUID, node_ids: Collection[uuid.UUID], now: datetime
) -> set[uuid.UUID]:
    """The nodes in ``node_ids`` the user may practise: the batch form of a node check."""
    wanted = set(node_ids)
    if not wanted:
        return set()
    summary = await get_access_summary(session, user_id, now)
    found = await tax.get_nodes(session, list(wanted))
    chains = await tax.get_ancestors(session, [n.id for n in found])
    tracks: dict[uuid.UUID, uuid.UUID | None] = {}
    for vid in {n.syllabus_version_id for n in found}:
        version = await tax.get_syllabus_version(session, vid)
        tracks[vid] = None if version is None else version.track_id
    out = set()
    for node in found:
        chain = [*chains.get(node.id, []), node]
        track = tracks[node.syllabus_version_id]
        if (any(n.is_free for n in chain) or summary.covers("node", *(n.id for n in chain))
                or summary.covers("syllabus_version", node.syllabus_version_id)
                or (track is not None and summary.covers("track", track))):  # fmt: skip
            out.add(node.id)
    return out


async def offers_for_track(session: AsyncSession, track_id: uuid.UUID) -> list[uuid.UUID]:
    """Active products that open content in the track: ``details.upgrade`` on a 403."""
    return [p.id for p in await catalogue.list_products(session, track_id=track_id,
                                                        active_only=True)]  # fmt: skip


@nfr.consumer(CONSUMER, [ENTITLEMENT_CHANGED])
async def on_entitlement_changed(session: AsyncSession, events: list[nfr.EventEnvelope]) -> None:
    del session
    for user_id in {e.payload["user_id"] for e in events}:
        await invalidate(uuid.UUID(str(user_id)))
