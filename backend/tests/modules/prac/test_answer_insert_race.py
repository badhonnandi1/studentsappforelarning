"""07 §C.3: the same ``answer_id`` inserted by another session between this one's duplicate
check and its insert. ``ON CONFLICT DO NOTHING`` reports no row, and the save answers as a
duplicate of the stored row instead of applying the effects twice."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import RewardTransaction
from app.modules.prac.internal.repositories import attempts
from app.modules.prac.internal.services import answer_save
from tests.modules.prac.conftest import Bank, answer, body, live, start

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


async def test_an_insert_lost_to_another_session_replays(
    session: AsyncSession, bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    qid, version = await live(session, bank)
    out = await start(session, bank, "similar", question_ids=[str(qid)])
    real = attempts.insert_answer

    async def raced(s: AsyncSession, values: dict[str, Any]) -> bool:
        assert await real(s, values)  # the other session's row
        return False  # and this insert did nothing

    monkeypatch.setattr(attempts, "insert_answer", raced)
    got = await answer(session, out["session_id"], body(version), user=bank.student)
    assert got.duplicate is True
    async with session.begin():
        rewards = await session.scalar(select(func.count()).select_from(RewardTransaction))
    assert rewards == 0


def test_a_vanished_conflict_row_is_an_error() -> None:
    with pytest.raises(RuntimeError, match="conflicting answer row is missing"):
        answer_save._present(None)
