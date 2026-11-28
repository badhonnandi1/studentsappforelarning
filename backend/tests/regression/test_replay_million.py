"""The 1M replay gate (07 §C.13, F.1 #3), run nightly and before merge, never in the normal
suite: 1,000 learners x 1,000 answers, the same stream and checks as the 20,000 version.

    REPLAY_MILLION=1 REPLAY_CONCURRENCY=32 uv run pytest -m slow tests/regression/test_replay_million.py

The marker alone would put it in ``scripts/check.sh`` (which runs ``slow`` tests), so it also
needs ``REPLAY_MILLION=1``.
"""

from __future__ import annotations

import os

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.regression.conftest import CONCURRENCY
from tests.regression.replay_run import run_replay

pytestmark = [
    pytest.mark.concurrency,
    pytest.mark.slow,
    pytest.mark.skipif(os.environ.get("REPLAY_MILLION") != "1", reason="set REPLAY_MILLION=1"),
]


async def test_replay_million(
    replay_engine: AsyncEngine, app_redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    stats = await run_replay(replay_engine, app_redis, monkeypatch, learners=1000,
                             per_learner=1000, seed=1_000_000, concurrency=CONCURRENCY)  # fmt: skip
    assert stats["answers"] == 1_000_000
    assert stats["duplicates"] > 40_000
