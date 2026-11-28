"""Play a replay stream through the service layer and check every projection (07 §C.13).

- ``play``: learners run concurrently on a committed database, one connection each; every
  learner's events run in its own order, each at its own frozen ``now``: session start, then
  ``answer_save.save`` (the answer transaction: notebook, ANL, GAM, outbox). Retries must come
  back ``duplicate``. The caller patches quotas out (learners answer past the free limit).
- ``drain_boards``: the outbox's ``reward.granted`` rows through the board consumer.
- ``verify``: every (learner, enrolment) through the weekly audit's comparison (notebook,
  topic_progress, daily_study, ledger keys, totals, daily activity, streak) finds nothing;
  ``count(distinct idempotency_key) = count(*)``; one stored answer per answer id; and the boards
  rebuilt after ``FLUSHALL`` equal the live ones.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.modules.anl.internal.jobs import audit
from app.modules.gam.contracts.events import REWARD_GRANTED
from app.modules.gam.internal.boards import apply, keys, rebuild
from app.modules.gam.internal.models import RewardTransaction
from app.modules.nfr.internal.models import OutboxEvent
from app.modules.nfr.internal.repositories.outbox import to_envelope
from app.modules.prac.contracts.answers import SaveAnswerRequest
from app.modules.prac.internal.models import AttemptAnswer
from app.modules.prac.internal.schemas.sessions import StartSessionIn
from app.modules.prac.internal.services import answer_save, session_start
from app.shared.dhaka_date import DHAKA, dhaka_date
from tests.modules.gam.boards_rig import all_boards
from tests.modules.prac.conftest import Bank, actor_for
from tests.regression.replay_gen import Event, Send, Start

WINDOW = timedelta(hours=6)
PAGE = 500
Learner = tuple[uuid.UUID, uuid.UUID]  # (user, enrolment)


@dataclass
class Played:
    learners: list[Learner]
    answers: int = 0
    duplicates: int = 0
    first: datetime | None = None
    last: datetime | None = None
    errors: list[str] = field(default_factory=list)


async def extend_partitions(session: AsyncSession, today: date, days: int) -> None:
    async with session.begin():
        for table in ("platform.outbox", "platform.processed_events"):
            await session.execute(text("SELECT platform.create_range_partitions(:t, 'day', :a, :d)"),
                                  {"t": table, "a": days, "d": today})  # fmt: skip


def _body(e: Send, version: uuid.UUID) -> SaveAnswerRequest:
    since = int((e.device_at - e.synced_at).total_seconds() * 1000)
    return SaveAnswerRequest.model_validate({
        "answer_id": str(e.answer_id), "question_version_id": str(version), "lang": "bn",
        "response": {"selected": [e.selected] if e.selected else []},
        "time_spent_ms": e.time_spent_ms, "answered_at": e.device_at.isoformat(),
        "client": {"last_server_sync": e.synced_at.isoformat(), "monotonic_since_sync_ms": since},
    })  # fmt: skip


async def _one(
    session: AsyncSession, bank: Bank, learner: Learner, events: list[Event], size: int,
    played: Played,
) -> None:  # fmt: skip
    user, enrolment = learner
    opened: dict[int, tuple[uuid.UUID, list[uuid.UUID]]] = {}
    for e in events:
        if isinstance(e, Start):
            body = StartSessionIn(client_session_id=uuid.uuid4(), enrolment_id=enrolment,
                                  kind="chapter", node_id=bank.free, count=size)  # fmt: skip
            out = await session_start.start(session, actor_for(user), body, e.at, lite=False)
            opened[e.session] = (uuid.UUID(str(out["session_id"])),
                                 [uuid.UUID(str(i["question_version_id"])) for i in out["items"]])  # fmt: skip
            continue
        sid, items = opened[e.session]
        result = await answer_save.save(session, actor_for(user), sid, _body(e, items[e.item]),
                                        e.at, window=WINDOW)  # fmt: skip
        if result.duplicate != e.duplicate:
            played.errors.append(f"{e.answer_id}: duplicate={result.duplicate}")
        played.duplicates += e.duplicate
        played.answers += not e.duplicate
    if events:
        played.first = min(played.first or events[0].at, events[0].at)
        played.last = max(played.last or events[-1].at, events[-1].at)


async def each(engine: AsyncEngine, items: list[Learner], concurrency: int,
               work: Callable[[AsyncSession, int, Learner], Awaitable[None]]) -> None:  # fmt: skip
    """``work`` for every learner, ``concurrency`` at a time, one session (connection) each."""
    queue: asyncio.Queue[tuple[int, Learner]] = asyncio.Queue()
    for pair in enumerate(items):
        queue.put_nowait(pair)

    async def worker() -> None:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            while not queue.empty():
                index, learner = queue.get_nowait()
                await work(session, index, learner)

    await asyncio.gather(*(worker() for _ in range(concurrency)))


async def play(engine: AsyncEngine, bank: Bank, played: Played, size: int, concurrency: int,
               events_of: Callable[[int], list[Event]]) -> None:  # fmt: skip
    async def work(session: AsyncSession, index: int, learner: Learner) -> None:
        await _one(session, bank, learner, events_of(index), size, played)

    await each(engine, played.learners, concurrency, work)
    assert played.errors == [], played.errors[:10]


async def drain_boards(session: AsyncSession) -> int:
    after: tuple[datetime, uuid.UUID] | None = None
    done = 0
    while True:
        async with session.begin():
            stmt = select(OutboxEvent).where(OutboxEvent.event_type == REWARD_GRANTED)
            if after is not None:
                stmt = stmt.where(
                    func.row(OutboxEvent.recorded_at, OutboxEvent.id) > func.row(*after)
                )
            rows = (await session.scalars(stmt.order_by(OutboxEvent.recorded_at, OutboxEvent.id)
                                          .limit(PAGE))).all()  # fmt: skip
            if rows:
                await apply.on_rewards(session, [to_envelope(r) for r in rows])
        if not rows:
            return done
        done += len(rows)
        after = (rows[-1].recorded_at, rows[-1].id)


async def verify(
    engine: AsyncEngine, redis: Redis, played: Played, concurrency: int
) -> dict[str, int]:
    if played.first is None or played.last is None:
        raise AssertionError("nothing was played")
    now = played.last + timedelta(hours=1)
    found: dict[str, list[str]] = {}

    async def work(session: AsyncSession, _index: int, learner: Learner) -> None:
        async with session.begin():
            if diff := await audit.audit_pair(session, learner[0], learner[1], now):
                found[str(learner[0])] = diff[:20]

    await each(engine, played.learners, concurrency, work)
    assert found == {}, dict(list(found.items())[:5])
    async with AsyncSession(engine) as session, session.begin():
        t = RewardTransaction
        rows, unique = (await session.execute(select(func.count(), func.count(func.distinct(
            func.row(t.user_id, t.idempotency_key)))))).one()  # fmt: skip
        stored = await session.scalar(select(func.count()).select_from(AttemptAnswer))
    assert rows == unique, (rows, unique)
    assert stored == played.answers, (stored, played.answers)
    before = await all_boards(redis)
    await redis.flushdb()
    async with AsyncSession(engine) as session, session.begin():
        for period in _periods(played.first, played.last):
            await rebuild.rebuild(session, period, None, now)
    after = await all_boards(redis)
    assert after == before, sorted(set(after) ^ set(before))[:10]
    return {"answers": int(stored or 0), "ledger_rows": int(rows), "boards": len(after),
            "duplicates": played.duplicates}  # fmt: skip


def _periods(first: datetime, last: datetime) -> list[keys.Period]:
    seen: dict[str, keys.Period] = {}
    day = dhaka_date(first)
    while day <= dhaka_date(last) + timedelta(days=1):
        at = datetime.combine(day, time(12), DHAKA)
        for name in keys.PERIODS:
            p = keys.period_of(name, at)
            seen.setdefault(f"{p.name}:{p.key}", p)
        day += timedelta(days=1)
    return list(seen.values())
