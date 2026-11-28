"""GAM (rewards): XP, levels, daily goals and streaks (07 §C.6). Public API of the module.

Other modules import only from here and from ``gam.contracts``.

- ``record_answer_rewards(session, ctx)``: inside the answer transaction's GAM savepoint (PRAC
  wires it in step 6), exactly once per new answer.
- ``get_streak(session, user_id, now)``: the streak as shown (today counts, pending days
  settled in memory).
- ``reward_keys``: the only builder of ledger idempotency keys.
"""

from __future__ import annotations

from typing import Any

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import (
    AnswerRewardContext,
    GoalView,
    NearbyAnswer,
    NotebookTransition,
    RewardOutcome,
    StreakView,
)
from app.modules.gam.internal.services.answer_rewards import record_answer_rewards
from app.modules.gam.internal.services.summary import get_streak

CODE = "GAM"
SCHEMA = "rewards"

__all__ = ["CODE", "SCHEMA", "AnswerRewardContext", "GoalView", "NearbyAnswer",
           "NotebookTransition", "RewardOutcome", "StreakView", "get_streak", "job_handlers",
           "periodic_jobs", "record_answer_rewards", "reward_keys", "routers"]  # fmt: skip


def routers() -> list[Any]:
    from app.modules.gam.internal.routes import rewards

    return [rewards.router]


def job_handlers() -> dict[str, Any]:
    from app.modules.gam.internal.services import settle_job

    return {settle_job.KIND: settle_job.handle}


def periodic_jobs() -> list[Any]:
    from app.modules.gam.internal.services import settle_job

    return [settle_job.PERIODIC]
