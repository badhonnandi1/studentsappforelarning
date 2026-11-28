"""Rewards routes (07 §D.1): summary, the daily goal (from tomorrow) and the history page."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from tests.modules.gam.conftest import Learner, reward
from tests.support.full_app import STUDENT, student_session

pytestmark = [pytest.mark.db]


async def test_summary_goal_and_history(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock
) -> None:
    me = Learner(STUDENT, STUDENT)
    now = clock.now()
    await reward(session, *[me.answer(now) for _ in range(12)])
    headers = (await student_session(session, STUDENT, now))[0]
    summary = (await api.get("/v1/rewards/summary", headers=headers)).json()
    assert (summary["xp_total"], summary["level"], summary["xp_into_level"]) == (70, 1, 70)
    assert summary["today"] | {"dhaka_date": None} == {
        "dhaka_date": None, "xp": 70, "goal_xp": 50, "goal_reached": True, "answers": 12,
        "capped": False}  # fmt: skip
    assert summary["streak"] == {"length": 1, "longest": 1, "freezes_held": 0,
                                 "today_counted": True, "at_risk": False}  # fmt: skip
    bad = await api.put("/v1/rewards/daily-goal", json={"goal_xp": 30}, headers=headers)
    assert (bad.status_code, bad.json()["error"]["code"]) == (422, "invalid_goal")
    goal = await api.put("/v1/rewards/daily-goal", json={"goal_xp": 100}, headers=headers)
    assert goal.json()["goal_xp_pending"] == 100
    pending = (await api.get("/v1/rewards/summary", headers=headers)).json()["pending_goal"]
    assert (pending["xp"], pending["from"]) == (100, goal.json()["effective_from"])
    assert (await api.get("/v1/rewards/summary", headers=headers)).json()["today"]["goal_xp"] == 50
    first = (await api.get("/v1/rewards/history", params={"limit": 20}, headers=headers)).json()
    assert len(first["items"]) == 20
    rest = await api.get("/v1/rewards/history", headers=headers,
                         params={"limit": 20, "cursor": first["next_cursor"]})  # fmt: skip
    assert (len(rest.json()["items"]), rest.json()["next_cursor"]) == (5, None)
