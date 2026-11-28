"""GAM (rewards): XP, levels, daily goals and streaks (07 §C.6). Public API of the module.

Other modules import only from here and from ``gam.contracts``.

- ``record_answer_rewards(session, ctx)``: inside the answer transaction's GAM savepoint (PRAC
  wires it in step 6), exactly once per new answer.
- ``get_streak(session, user_id, now)``: the streak as shown (today counts, pending days
  settled in memory).
- ``answer_outcome(session, user_id, answer_id, on, now)``: what a replayed
  answer shows (its XP by ledger keys, the streak, that day's goal).
- ``enqueue_repair(session, user_id, answer_id, now)`` and ``register_answer_loader(fn)``: the
  savepoint-failure path; PRAC registers the loader at startup (GAM may not import PRAC).
- ``rebuild_totals(session, user_id, contexts, now, compare=False) -> Rebuilt``: the answer and goal
  keys replayed from the facts PRAC supplies, compared with the ledger; totals reset from it.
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
from app.modules.gam.internal.services.rebuild import Rebuilt, rebuild_totals
from app.modules.gam.internal.services.repair import enqueue as enqueue_repair
from app.modules.gam.internal.services.repair import register_answer_loader
from app.modules.gam.internal.services.replay import answer_outcome
from app.modules.gam.internal.services.summary import get_streak

CODE = "GAM"
SCHEMA = "rewards"

__all__ = ["CODE", "SCHEMA", "AnswerRewardContext", "GoalView", "NearbyAnswer",
           "NotebookTransition", "Rebuilt", "RewardOutcome", "StreakView", "answer_outcome",
           "enqueue_repair", "get_streak", "job_handlers", "periodic_jobs",
           "rebuild_totals", "record_answer_rewards", "register_answer_loader", "reward_keys",
           "routers"]  # fmt: skip


def routers() -> list[Any]:
    from app.modules.gam.internal.routes import rewards

    return [rewards.router]


def job_handlers() -> dict[str, Any]:
    from app.modules.gam.internal.services import repair, settle_job

    return {settle_job.KIND: settle_job.handle, repair.KIND: repair.handle}


def periodic_jobs() -> list[Any]:
    from app.modules.gam.internal.services import settle_job

    return [settle_job.PERIODIC]
