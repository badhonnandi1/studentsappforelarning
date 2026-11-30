"""``scripts/seed_bank.py`` end to end (06 §F.1 #2 and #7, locally): 200 questions of all 10
types go create → submit → blind verification → publish. Their events are then fed to the
render and search consumers, as the relay would, and every one is selectable. The bank's TeX
renders with no ``rendering_failures``, a rerun adds nothing, and the seed refuses outside local
and test."""

from __future__ import annotations

from collections import Counter

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import crypto
from app.core.settings import Settings
from app.modules import qb
from app.modules.nfr.internal.repositories import outbox
from app.modules.nfr.internal.services.consumer import consumers
from app.modules.qb.internal.models import Question, RenderingFailure
from app.modules.qb.internal.render import render_job
from app.modules.qb.internal.services import search_index
from scripts import dev_bank, seed_bank, seed_curriculum
from scripts.seed_dev import DevOnlyError
from tests.modules.tax.conftest import NOW

pytestmark = [pytest.mark.db, pytest.mark.slow]
TEST = Settings(_env_file=None, app_env="test")


@pytest.fixture(autouse=True)
async def keys(app_redis: Redis) -> None:
    del app_redis
    await crypto.init_crypto(TEST)


async def drain(session: AsyncSession) -> int:
    """Hand every unrelayed event to the render and search consumers; returns the count."""
    specs = [s for s in consumers() if s.name in {render_job.CONSUMER, search_index.CONSUMER}]
    total = 0
    while True:
        async with session.begin():
            rows = await outbox.fetch_unrelayed(session, 200)
            for spec in specs:
                await spec.handler(session, [outbox.to_envelope(r) for r in rows
                                             if r.event_type in spec.event_types])  # fmt: skip
            for row in rows:
                row.relayed_at = NOW
        if not rows:
            return total
        total += len(rows)


async def test_bank_is_published_rendered_indexed_and_selectable(session: AsyncSession) -> None:
    await seed_curriculum.seed(session, seed_curriculum.SEED_DIR, NOW)
    published = await seed_bank.seed(session, TEST, NOW)
    assert len(published) == dev_bank.PER_TYPE * 10
    assert await drain(session) > 0
    async with session.begin():
        types = Counter((await session.scalars(select(Question.type))).all())
        failures = await session.scalar(select(func.count()).select_from(RenderingFailure))
        live = await qb.get_selectable_versions(session, qb.SelectableFilter(limit=500))
    assert types == dict.fromkeys(qb.QUESTION_TYPES, dev_bank.PER_TYPE)
    assert failures == 0
    assert {c.question_version_id for c in live} == set(published)
    assert await seed_bank.seed(session, TEST, NOW) == []  # a rerun tops up nothing


async def test_refuses_outside_local_and_test(session: AsyncSession) -> None:
    with pytest.raises(DevOnlyError):
        await seed_bank.seed(session, TEST.model_copy(update={"app_env": "staging"}), NOW)
