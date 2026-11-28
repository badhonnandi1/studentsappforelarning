"""The ``AnswerResult`` a learner sees (07 §D.1): the receipt only in Test mode; in Learn mode
(and in Test-mode results revealed at completion) the score, the key, the explanation and XP."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import gam, qb
from app.modules.prac.contracts.answers import AnswerResult
from app.modules.prac.internal.models import AttemptAnswer
from app.modules.prac.internal.services import answer_score


def views(rewards: gam.RewardOutcome | None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if rewards is None:
        return None, None
    s, g = rewards.streak, rewards.goal
    return ({"length": s.length, "longest": s.longest, "freezes_held": s.freezes_held,
             "today_counted": s.today_counted},
            {"dhaka_date": g.dhaka_date.isoformat(), "xp": g.xp, "goal_xp": g.goal_xp,
             "reached": g.reached})  # fmt: skip


def revealed(
    row: AttemptAnswer, version: qb.QuestionVersionDTO | None, *, duplicate: bool, xp: int,
    rewards: gam.RewardOutcome | None, pending: bool,
) -> AnswerResult:  # fmt: skip
    streak, goal = views(rewards)
    return AnswerResult(
        answer_id=row.id, duplicate=duplicate, question_version_id=row.question_version_id,
        is_correct=row.is_correct, marks_awarded=str(row.marks_awarded),
        answer_key=version.answer_key if version else None,
        explanation_html=answer_score.explanation(version, row.lang) if version else None,
        effective_at=row.effective_at, xp_awarded=xp, reward_pending=pending, streak=streak,
        goal=goal,
    )  # fmt: skip


async def result(
    session: AsyncSession, row: AttemptAnswer, mode: str, *, duplicate: bool,
    rewards: gam.RewardOutcome | None,
) -> AnswerResult:  # fmt: skip
    if mode != "learn":
        return AnswerResult(answer_id=row.id, duplicate=duplicate)
    found = await qb.get_versions(session, [row.question_version_id], include_key=True)
    return revealed(row, found[0] if found else None, duplicate=duplicate, rewards=rewards,
                    xp=rewards.xp_awarded if rewards else 0, pending=rewards is None)  # fmt: skip


async def reveal_all(
    session: AsyncSession, rows: Sequence[AttemptAnswer], xp: Mapping[Any, int]
) -> list[AnswerResult]:
    """Test-mode results at completion: one version read for the batch."""
    found = await qb.get_versions(session, list({r.question_version_id for r in rows}),
                                  include_key=True)  # fmt: skip
    by_id = {v.id: v for v in found}
    return [revealed(r, by_id.get(r.question_version_id), duplicate=False, rewards=None,
                     xp=xp.get(r.id, 0), pending=False) for r in rows]  # fmt: skip
