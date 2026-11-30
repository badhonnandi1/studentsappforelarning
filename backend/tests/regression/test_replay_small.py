"""The replay gate in CI (07 §C.13 item 6, F.1 #3): 20,000 answers from 20 learners, with
retries, offline reordering inside the 6 h window, midnight and the Saturday boundary, played
concurrently through the service layer; every projection then equals its rebuild from scratch,
no reward key is held twice and the boards rebuilt after ``FLUSHALL`` equal the live ones."""

from __future__ import annotations

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.regression.conftest import CONCURRENCY
from tests.regression.replay_run import run_replay

pytestmark = [pytest.mark.concurrency, pytest.mark.slow]


async def test_replay_20k(
    replay_engine: AsyncEngine, app_redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    stats = await run_replay(replay_engine, app_redis, monkeypatch, learners=20,
                             per_learner=1000, seed=20260, concurrency=CONCURRENCY)  # fmt: skip
    assert stats["answers"] == 20_000
    assert stats["duplicates"] > 500  # about 5% are retried
    assert stats["boards"] > 0
