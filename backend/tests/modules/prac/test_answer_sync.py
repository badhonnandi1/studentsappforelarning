"""Batch sync order (07 §C.4): answers are saved in effective-time order, whatever order the
request lists them in, so a late day is counted before the next day settles it."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security.actor import Actor
from app.modules.prac.contracts.answers import AnswerResult, SaveAnswerRequest
from app.modules.prac.internal.schemas.answers import SyncAnswer
from app.modules.prac.internal.services import answer_save, answer_sync
from tests.modules.prac.conftest import NOW, Bank, actor_for, body, live, start

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


async def test_sync_saves_in_effective_time_order(
    session: AsyncSession, bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = [(await live(session, bank))[1] for _ in range(5)]
    sid = (await start(session, bank, "chapter", node_id=str(bank.free)))["session_id"]
    now = NOW + timedelta(hours=1)

    def offline(i: int, minutes_ago: int, wall_minutes_ago: int) -> SyncAnswer:
        sync = now - timedelta(minutes=minutes_ago + 1)
        req = body(made[i], answered_at=(now - timedelta(minutes=wall_minutes_ago)).isoformat(),
                   client={"last_server_sync": sync.isoformat(), "monotonic_since_sync_ms": 60_000})  # fmt: skip
        return SyncAnswer.model_validate({**req.model_dump(mode="json"), "session_id": str(sid)})

    # the wall clock says the reverse of the monotonic evidence; the evidence wins
    answers = [offline(0, 5, 50), offline(1, 30, 10), offline(2, 20, 20)]
    saved: list[uuid.UUID] = []
    real = answer_save.save

    async def spy(s: AsyncSession, actor: Actor, sid: uuid.UUID, req: SaveAnswerRequest,
                  at: datetime, *, window: timedelta) -> AnswerResult:  # fmt: skip
        saved.append(req.answer_id)
        return await real(s, actor, sid, req, at, window=window)

    monkeypatch.setattr(answer_save, "save", spy)
    out = await answer_sync.sync(session, actor_for(bank.student), answers, now,
                                 window=timedelta(hours=6))  # fmt: skip
    assert [r.status for r in out] == ["stored"] * 3
    times = [r.result.effective_at for r in out if r.result is not None]
    assert times == [now - timedelta(minutes=m) for m in (5, 30, 20)]  # request order back
    assert saved == [answers[i].answer_id for i in (1, 2, 0)]
