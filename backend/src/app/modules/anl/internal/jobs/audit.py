"""``anl.audit.sample`` (07 §C.7, §C.13; 01 ``analytics.rebuild_audits``): every Friday 04:00
Dhaka, 1% of the (user, enrolment) pairs are rebuilt in memory and compared with the live
projections, without writing.

The sample is the pairs whose user hashes to this week's bucket of 100, so every pair is
audited once in 100 weeks and a rerun of the week audits the same pairs. ANL compares its own
``topic_progress`` and ``daily_study``; PRAC, which owns the answers, registers the facts and
the check of the notebook and the GAM projections at startup (ANL never reads ``practice``).

One ``rebuild_audits`` row is recorded per run. With mismatches, the per-pair differences go
to the events bucket at ``details_key``, ``rebuild_mismatch`` is logged at error level (the
alert) and ``anl.rebuild_mismatch`` is published.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.storage import get_storage
from app.modules import nfr
from app.modules.anl.contracts.events import REBUILD_MISMATCH, RebuildMismatch
from app.modules.anl.contracts.facts import AnswerFact
from app.modules.anl.internal.models import RebuildAudit
from app.modules.anl.internal.repositories import progress
from app.modules.anl.internal.services.rebuild import rebuild_user
from app.modules.nfr.contracts.jobs import JobContext
from app.shared.dhaka_date import DHAKA

log = structlog.get_logger(__name__)
KIND = "anl.audit.sample"
FRIDAY = 4
BUCKETS = 100  # one bucket a week: 1%
MAX_SAMPLE = 5000  # a bound on one run; more pairs than this wait for their next turn
MAX_LISTED = 100  # differences kept per pair in the details
PERIODIC = nfr.Periodic(KIND, "maintenance", nfr.weekly_dhaka(FRIDAY, time(4), "anl-audit"))

Facts = Callable[[AsyncSession, uuid.UUID, uuid.UUID], Awaitable[list[AnswerFact]]]
Check = Callable[[AsyncSession, uuid.UUID, uuid.UUID, datetime], Awaitable[list[str]]]


@dataclass(frozen=True)
class Source:
    facts: Facts
    check: Check


_sources: list[Source] = []


def register_source(facts: Facts, check: Check) -> None:
    """PRAC at startup: the facts of a pair and the check of its own and GAM's projections."""
    _sources[:] = [Source(facts, check)]


def bucket_of(now: datetime) -> int:
    year, week, _ = now.astimezone(DHAKA).isocalendar()
    return (year * 53 + week) % BUCKETS


async def audit_pair(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID, now: datetime
) -> list[str]:
    if not _sources:
        raise RuntimeError("no audit source registered (prac.startup() not run)")
    source = _sources[0]
    facts = await source.facts(session, user_id, enrolment_id)
    found = await rebuild_user(session, user_id, enrolment_id, facts, compare=True)
    return found + await source.check(session, user_id, enrolment_id, now)


async def run(
    session: AsyncSession, now: datetime, *, bucket: int | None = None, buckets: int = BUCKETS
) -> RebuildAudit:
    pairs = await progress.sample(session, bucket_of(now) % buckets if bucket is None else bucket,
                                  buckets, MAX_SAMPLE)  # fmt: skip
    details = []
    for user_id, enrolment_id in pairs:
        if found := await audit_pair(session, user_id, enrolment_id, now):
            details.append({"user_id": str(user_id), "track_enrolment_id": str(enrolment_id),
                            "count": len(found), "differences": found[:MAX_LISTED]})  # fmt: skip
    audit = RebuildAudit(id=uuid7(), run_at=now, sample_size=len(pairs), mismatches=len(details))
    if details:
        audit.details_key = await _store(audit.id, now, details)
        log.error("rebuild_mismatch", audit_id=str(audit.id), mismatches=len(details),
                  sample_size=len(pairs))  # fmt: skip
        payload = RebuildMismatch(audit_id=audit.id, sample_size=len(pairs),
                                  mismatches=len(details), details_key=audit.details_key)  # fmt: skip
        await nfr.publish(session, nfr.make_event(
            REBUILD_MISMATCH, aggregate_type="rebuild_audit", aggregate_id=audit.id,
            payload=payload.model_dump(mode="json"), now=now))  # fmt: skip
    session.add(audit)
    await session.flush()
    log.info("rebuild_audit", audit_id=str(audit.id), sample_size=len(pairs),
             mismatches=len(details))  # fmt: skip
    return audit


async def _store(audit_id: uuid.UUID, now: datetime, details: list[dict[str, Any]]) -> str:
    storage = get_storage()
    key = f"audits/rebuild/{now.astimezone(DHAKA):%Y-%m-%d}/{audit_id}.json"
    await storage.put_object(storage.settings.s3_bucket_events, key,
                             json.dumps(details).encode(), "application/json")  # fmt: skip
    return key


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    """``buckets`` (default 100) and ``bucket`` let an operator rerun a wider or other slice."""
    await run(ctx.session, ctx.now, bucket=payload.get("bucket"),
              buckets=int(payload.get("buckets", BUCKETS)))  # fmt: skip
