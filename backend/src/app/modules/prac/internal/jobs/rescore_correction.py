"""``prac.rescore_correction`` (queue ``rescoring``; 07 §C.1 step 11, §B.4).

The ``prac.rescoring`` consumer of ``correction.created`` enqueues the first run. Each run:

- takes the next batch of up to 1,000 practice answers to the old version from the cursor's
  partition (empty partitions are skipped in the same run), cut to its first 25 learners: the
  run locks their notebook, ANL and GAM rows until it commits, and an answer save of theirs
  must not wait past its 2 s timeout;
- applies it (``apply_adjustments``) in the job's transaction;
- emits ``rescoring.progress`` with cumulative counts;
- enqueues the next run with the advanced cursor in the payload.

A run that fails rolls back whole and is retried from the same cursor, so a kill mid-way
resumes without losing or repeating work. After the last partition the job emits
``rescoring.completed`` and starts ``prac.rescore_notify``. That job pages through the
affected users, 1,000 per run, and sends each one notice (PLAN, dedupe per correction).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr, plan, qb
from app.modules.cms.contracts.events import (
    CORRECTION_CREATED,
    RESCORING_COMPLETED,
    RESCORING_PROGRESS,
    CorrectionCreated,
    RescoringCompleted,
    RescoringProgress,
)
from app.modules.nfr.contracts.events import EventEnvelope
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.prac.internal.repositories import rescoring as repo
from app.modules.prac.internal.services.adjustments import Rescore, apply_adjustments

KIND = "prac.rescore_correction"
NOTIFY_KIND = "prac.rescore_notify"
QUEUE = "rescoring"
BATCH = 1000
USERS = 25  # learners per run: their rows stay locked until the run commits
CONSUMER = "prac.rescoring"


def first_payload(correction_id: uuid.UUID, question_id: uuid.UUID, old: uuid.UUID,
                  new: uuid.UUID) -> dict[str, Any]:  # fmt: skip
    return {"correction_id": str(correction_id), "question_id": str(question_id),
            "old_version_id": str(old), "new_version_id": str(new), "partition": 0,
            "after": None, "processed": 0, "changed": 0, "total_estimate": None}  # fmt: skip


@nfr.consumer(CONSUMER, [CORRECTION_CREATED], queue=QUEUE)
async def on_correction(session: AsyncSession, events: list[EventEnvelope]) -> None:
    now = datetime.now(UTC)
    for event in events:
        body = CorrectionCreated.model_validate(event.payload)
        await nfr.enqueue(session, KIND, first_payload(body.correction_id, body.question_id,
                          body.old_version_id, body.new_version_id), now=now, queue=QUEUE,
                          dedupe_key=f"rescore:{body.correction_id}:start")  # fmt: skip


async def _rescore(session: AsyncSession, p: dict[str, Any]) -> Rescore:
    old = (await qb.get_versions(session, [uuid.UUID(p["old_version_id"])]))[0]
    new = await qb.version_state(session, uuid.UUID(p["new_version_id"]))
    if new is None:  # pragma: no cover - published versions are never deleted
        raise RuntimeError("the corrected version is missing")
    return Rescore(uuid.UUID(p["correction_id"]), uuid.UUID(p["question_id"]), new.type,
                   new.answer_key, old.marks)  # fmt: skip


def _after(value: list[str] | None) -> repo.Pair | None:
    return None if value is None else (uuid.UUID(value[0]), uuid.UUID(value[1]))


async def _emit(session: AsyncSession, event_type: str, body: Any, now: datetime) -> None:
    await nfr.publish(session, nfr.make_event(
        event_type, aggregate_type="correction", aggregate_id=body.correction_id,
        payload=body.model_dump(mode="json"), now=now))  # fmt: skip


def _first_users(rows: list[Any], limit: int) -> list[Any]:
    """The rows of the first ``limit`` users (rows come in ``user_id`` order)."""
    users: set[uuid.UUID] = set()
    for n, row in enumerate(rows):
        users.add(row.user_id)
        if len(users) > limit:
            return rows[:n]
    return rows


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    session, p = ctx.session, dict(payload)
    r = await _rescore(session, p)
    old_version = uuid.UUID(p["old_version_id"])
    if p["total_estimate"] is None:
        p["total_estimate"] = await repo.estimate(session, old_version)
    part, after, rows = p["partition"], _after(p["after"]), []
    while part < repo.MODULUS:
        rows = list(await repo.batch(session, old_version, part, after, BATCH))
        if rows:
            break
        part, after = part + 1, None
    if rows:
        fetched, rows = len(rows), _first_users(rows, USERS)
        applied = await apply_adjustments(session, r, rows, ctx.now)
        p["processed"] += len(rows)
        p["changed"] += applied.changed
        after = (rows[-1].user_id, rows[-1].id)
        if fetched < BATCH and len(rows) == fetched:
            part, after = part + 1, None
    p["partition"], p["after"] = part, None if after is None else [str(after[0]), str(after[1])]
    if part < repo.MODULUS:
        await _emit(session, RESCORING_PROGRESS, RescoringProgress(
            correction_id=r.correction_id, processed=p["processed"], changed=p["changed"],
            total_estimate=p["total_estimate"],
            cursor={"partition": part, "after": p["after"]}), ctx.now)  # fmt: skip
        step = f"{part}:{'-'.join(p['after'] or ['start'])}"
        await nfr.enqueue(session, KIND, p, now=ctx.now, queue=QUEUE,
                          dedupe_key=f"rescore:{r.correction_id}:{step}")  # fmt: skip
        return
    affected = await repo.affected_count(session, r.correction_id)
    await _emit(session, RESCORING_COMPLETED, RescoringCompleted(
        correction_id=r.correction_id, processed=p["processed"], changed=p["changed"],
        affected_users=affected), ctx.now)  # fmt: skip
    await nfr.enqueue(session, NOTIFY_KIND, {"correction_id": str(r.correction_id), "after": None},
                      now=ctx.now, queue=QUEUE,
                      dedupe_key=f"rescore-notify:{r.correction_id}:start")  # fmt: skip


async def notify(ctx: JobContext, payload: dict[str, Any]) -> None:
    correction_id = uuid.UUID(payload["correction_id"])
    after = uuid.UUID(payload["after"]) if payload["after"] else None
    page = await repo.affected_page(ctx.session, correction_id, after, BATCH)
    for user_id, count in page:
        await plan.notify(ctx.session, user_id, "correction", "prac.correction", {"count": count},
                          f"correction:{correction_id}", now=ctx.now,
                          deep_link="app://practice/mistakes")  # fmt: skip
    if len(page) == BATCH:
        last = str(page[-1][0])
        await nfr.enqueue(ctx.session, NOTIFY_KIND, {"correction_id": str(correction_id),
                          "after": last}, now=ctx.now, queue=QUEUE,
                          dedupe_key=f"rescore-notify:{correction_id}:{last}")  # fmt: skip
