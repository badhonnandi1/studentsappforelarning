"""The rescoring benchmark (07 F.1 #7): a practice correction rescores 100,000 synthetic answers
in under 10 minutes, and answer saves running meanwhile keep p95 < 200 ms.

Marker ``load``: never in CI. Run it and record the figures in the build report:

    uv run pytest -m load tests/regression/test_rescore_benchmark.py -s -n 0 --no-cov

The answers are inserted with SQL (10,000 learners x 10 answers to one version, half of them
choosing the option the correction makes right), so the job does the full work for every one:
an adjustment row each, the notebook and ANL rebuilt for every learner, +3 for 50,000
answers, then one notice per learner. One other learner keeps answering through the service
layer on its own connection the whole time. Both share one event loop, so the save latency
includes the rescorer's Python time: a pessimistic figure for a separate API process.
"""

from __future__ import annotations

import asyncio
import os
import statistics
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import structlog
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import pay, prac
from app.modules.prac.contracts.answers import SaveAnswerRequest
from app.modules.prac.internal.schemas.sessions import StartSessionIn
from app.modules.prac.internal.services import answer_save, session_start
from tests.modules.prac.conftest import NOW, Bank, actor_for, live, make_bank
from tests.modules.prac.rescore_rig import run, successor
from tests.regression.replay_run import make_learners, unlimited

pytestmark = [pytest.mark.load, pytest.mark.concurrency]
log = structlog.get_logger(__name__)
ANSWERS = int(os.environ.get("RESCORE_ANSWERS", "100000"))
PER_LEARNER = 10
SYNTHETIC = text("""
WITH learners AS (
    SELECT gen_random_uuid() AS user_id, gen_random_uuid() AS enrolment_id
    FROM generate_series(1, :learners)
), users AS (
    INSERT INTO identity.users (id, date_of_birth) SELECT user_id, DATE '2008-01-01' FROM learners
), enrolments AS (
    INSERT INTO identity.track_enrolments (id, user_id, track_id, syllabus_version_id, exam_year,
                                           version_lang)
    SELECT enrolment_id, user_id, :track, :syllabus, :year, 'bn' FROM learners
)
INSERT INTO practice.attempt_answers (id, user_id, track_enrolment_id, context, question_id,
    question_version_id, lang, response, is_correct, marks_awarded, time_spent_ms, answered_at,
    received_at, effective_at, effective_dhaka_date, effective_source)
SELECT gen_random_uuid(), l.user_id, l.enrolment_id, 'practice_learn', :question, :version, 'bn',
       jsonb_build_object('selected', jsonb_build_array(CASE WHEN n % 2 = 0 THEN 'kha' ELSE 'ga'
       END)), n % 2 = 1, CASE WHEN n % 2 = 1 THEN 1 ELSE 0 END, 20000, at, at, at,
       (at AT TIME ZONE 'Asia/Dhaka')::date, 'receipt'
FROM learners l, generate_series(1, :per) AS n,
     LATERAL (SELECT CAST(:now AS timestamptz) - make_interval(mins => n * 7)) AS t(at)
""")


async def _seed(engine: AsyncEngine, bank: Bank) -> tuple[uuid.UUID, uuid.UUID]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        qid, vid = await live(session, bank)
        for _ in range(9):
            await live(session, bank)
        async with session.begin():
            await session.execute(SYNTHETIC, {
                "learners": ANSWERS // PER_LEARNER, "per": PER_LEARNER, "track": bank.track_id,
                "syllabus": bank.version_id, "year": NOW.year + 1, "question": qid,
                "version": vid, "now": NOW})  # fmt: skip
            await session.execute(text("ANALYZE practice.attempt_answers"))
    return qid, vid


async def _answering(engine: AsyncEngine, bank: Bank, done: asyncio.Event) -> list[float]:
    """One learner answering back to back until the rescoring settles; each save's latency."""
    async with AsyncSession(engine, expire_on_commit=False) as session:
        ((user, enrolment),) = await make_learners(session, bank, 1)
        timings: list[float] = []
        at = NOW
        while not done.is_set():
            body = StartSessionIn(client_session_id=uuid.uuid4(), enrolment_id=enrolment,
                                  kind="chapter", node_id=bank.free, count=5)  # fmt: skip
            out = await session_start.start(session, actor_for(user), body, at, lite=False)
            for item in out["items"]:
                at += timedelta(seconds=30)
                request = SaveAnswerRequest.model_validate({
                    "answer_id": str(uuid7()), "question_version_id": str(item["question_version_id"]),
                    "lang": "bn", "response": {"selected": ["ga"]}, "time_spent_ms": 20000,
                    "answered_at": at.isoformat()})  # fmt: skip
                started = time.perf_counter()
                await answer_save.save(session, actor_for(user), uuid.UUID(str(out["session_id"])),
                                       request, at, window=timedelta(hours=6))  # fmt: skip
                timings.append((time.perf_counter() - started) * 1000)
        return timings


async def test_rescore_100k(
    replay_engine: AsyncEngine, app_redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    del app_redis
    prac.startup()
    monkeypatch.setattr(pay, "consume_quota", unlimited)
    monkeypatch.setattr(pay, "refund_quota", unlimited)
    curator = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                    audience="admin", sso=True, amr=("mfa",))  # fmt: skip
    async with AsyncSession(replay_engine, expire_on_commit=False) as session:
        bank = await make_bank(session, curator)
    _, old = await _seed(replay_engine, bank)
    done = asyncio.Event()
    saver = asyncio.create_task(_answering(replay_engine, bank, done))
    await asyncio.sleep(1)  # the saver is warm before the correction lands
    started = time.perf_counter()
    async with AsyncSession(replay_engine, expire_on_commit=False) as session:
        await successor(session, old, {"correct": ["kha"]})
        await run(session, rounds=10_000)
    elapsed = time.perf_counter() - started
    done.set()
    timings = await saver
    async with AsyncSession(replay_engine) as session, session.begin():
        adjusted = await session.scalar(text("SELECT count(*) FROM practice.score_adjustments"))
    p95 = statistics.quantiles(timings, n=100)[94]
    figures = {"answers": ANSWERS, "adjusted": adjusted, "rescore_s": round(elapsed, 1),
               "saves": len(timings), "save_p50_ms": round(statistics.median(timings), 1),
               "save_p95_ms": round(p95, 1), "save_max_ms": round(max(timings), 1),
               "at": datetime.now(UTC).isoformat()}  # fmt: skip
    print("rescore benchmark", figures)  # noqa: T201 - the figures go into the build report
    assert adjusted >= ANSWERS  # plus any of the live learner's answers to that version
    assert elapsed < 600, figures
    assert p95 < 200, figures
