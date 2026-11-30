"""GAM staff actions (07 §D.3; 14 §3): flags review (``gam.review``), rule versions and board
rebuilds (``gam.rules``). Writes are audited and return what ``Idempotency-Key`` stores."""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.pagination import time_id_after, time_id_cursor
from app.core.security.actor import Actor
from app.modules import nfr, ops
from app.modules.gam.internal.boards import keys
from app.modules.gam.internal.boards.apply import REBUILD_KIND
from app.modules.gam.internal.engine import rules as rules_mod
from app.modules.gam.internal.models import RewardRule
from app.modules.gam.internal.repositories import flags as repo
from app.modules.gam.internal.services import flags
from app.shared.dhaka_date import DHAKA, dhaka_date


def _target(kind: str, value: Any) -> ops.AuditTarget:
    return ops.AuditTarget(type=kind, id=str(value))


async def list_flags(
    session: AsyncSession, *, hidden: bool | None, cursor: str | None, limit: int
) -> dict[str, Any]:
    after = time_id_after(cursor)
    async with session.begin():
        rows = await repo.page(session, hidden=hidden, after=after, limit=limit + 1)
    more, rows = len(rows) > limit, rows[:limit]
    last = rows[-1] if more else None
    return {"items": [flags.view(r) for r in rows],
            "next_cursor": time_id_cursor(last.last_flag_at, last.user_id)
            if last is not None and last.last_flag_at else None}  # fmt: skip


async def decide(
    session: AsyncSession, actor: Actor, user_id: uuid.UUID, *, hide: bool, reason: str,
    now: datetime, idem: nfr.Idem,
) -> Any:  # fmt: skip
    async with session.begin():
        row = await repo.get(session, user_id, lock=True)
        if row is None:
            raise NotFoundError("This learner has no board flags", code="flag_not_found")
        async with ops.audited(session, actor, "gam.board_flag.decide", _target("user", user_id),
                               reason=reason, before=flags.view(row), now=now) as audit:  # fmt: skip
            changed = row.hidden_from_boards != hide
            row.hidden_from_boards, row.reason = hide, reason
            row.reviewed_by, row.reviewed_at, row.updated_at = actor.user_id, now, now
            if not hide:
                row.recent = {}  # 20 new flags are needed to hide them again
            audit.after = flags.view(row)
        if changed:
            await flags.follow(session, user_id, now)
        return await idem.record(200, flags.view(row), None)


def _tomorrow(now: datetime) -> datetime:
    return datetime.combine(dhaka_date(now) + timedelta(days=1), time(0), DHAKA)


async def publish_rules(
    session: AsyncSession, actor: Actor, effective_from: datetime, body: dict[str, Any],
    now: datetime, idem: nfr.Idem,
) -> Any:  # fmt: skip
    if effective_from < _tomorrow(now):
        raise ValidationAppError("Rules take effect from tomorrow (Dhaka) at the earliest",
                                 code="invalid_effective_from")  # fmt: skip
    async with session.begin():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended('gam.rules', 0))")
        )
        version = (await session.scalar(select(func.max(RewardRule.version))) or 0) + 1
        try:
            rules_mod.RuleSet.model_validate({**body, "version": version,
                                              "effective_from": effective_from})  # fmt: skip
        except ValidationError as exc:
            raise ValidationAppError("The rules do not match the rule schema", code="invalid_rules",
                                     details={"errors": exc.errors(include_url=False,
                                                                   include_input=False)}) from exc  # fmt: skip
        taken = await session.scalar(select(RewardRule.version)
                                     .where(RewardRule.effective_from == effective_from))  # fmt: skip
        if taken is not None:
            raise ConflictError(
                "A rule version starts at that moment", code="duplicate_effective_from"
            )
        session.add(RewardRule(version=version, effective_from=effective_from, rules=body,
                               created_by=actor.user_id, created_at=now))  # fmt: skip
        async with ops.audited(session, actor, "gam.rules.publish", _target("reward_rules", version),
                               now=now) as audit:  # fmt: skip
            audit.after = {"version": version, "effective_from": effective_from.isoformat(),
                           "rules": body}  # fmt: skip
        out = await idem.record(201, {"version": version}, None)
    rules_mod.clear_cache()
    return out


async def request_rebuild(
    session: AsyncSession, actor: Actor, *, period: keys.PeriodName, period_key: str | None,
    track_id: uuid.UUID | None, now: datetime, idem: nfr.Idem,
) -> Any:  # fmt: skip
    p = keys.parse_period(period, period_key) if period_key else keys.period_of(period, now)
    if p.starts is not None and p.starts > now:
        raise ValidationAppError("That period has not started", code="invalid_period_key")
    payload = {"period": p.name, "period_key": p.key,
               "track": None if track_id is None else str(track_id)}  # fmt: skip
    async with session.begin():
        job_id = await nfr.enqueue(session, REBUILD_KIND, payload, now=now, queue="gam")
        async with ops.audited(session, actor, "gam.boards.rebuild", _target("board", p.key),
                               now=now) as audit:  # fmt: skip
            audit.after = payload | {"job_id": str(job_id)}
        return await idem.record(202, {"job_id": job_id}, job_id)
