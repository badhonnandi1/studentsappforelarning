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
- ``audit_user(session, user_id, contexts, now) -> list[str]``: ledger, totals, days and streak
  recomputed in memory and compared with the live rows (the rebuild audit and replay gate).
- ``record_correction_rewards(session, contexts) -> int``: +3 ``key_correction`` per answer, for
  one user and enrolment (PRAC rescoring).
- ``record_session_completed(session, ctx) -> SessionReward``: +10 for a session with at least
  5 answers (uncapped), inside PRAC's completion savepoint; ``enqueue_session_reward`` is its
  failure path. ``session_xp`` sums a session's XP by ledger keys; ``answers_xp`` maps
  answers to their XP.
- ``get_summary(session, user_id, now)`` and ``summary_small(full)``: the rewards summary in the
  caller's transaction, and the home card's cut of it.
- ``reward_keys``: the only builder of ledger idempotency keys.
- Leaderboards (step 8): the ``gam.board.apply`` consumer of ``reward.granted`` (registered on
  import), ``gam.board.rebuild`` and the daily ``gam.board.rollover``; ``GET /v1/leaderboards``.
- Friends (``/v1/friends``); board flags (the ``gam.board.flags`` consumer of
  ``answer.recorded`` and ``gam.board.member``); staff routes under ``/v1/admin/gam``.
"""

from __future__ import annotations

from typing import Any

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import (
    AnswerRewardContext,
    CorrectionRewardContext,
    GoalView,
    NearbyAnswer,
    NotebookTransition,
    RewardOutcome,
    SessionReward,
    SessionRewardContext,
    StreakView,
)
from app.modules.gam.internal.boards import apply as _board_consumer  # noqa: F401  (registers it)
from app.modules.gam.internal.services import flags as _flag_consumer  # noqa: F401  (registers it)
from app.modules.gam.internal.services.answer_rewards import record_answer_rewards
from app.modules.gam.internal.services.audit import audit_user
from app.modules.gam.internal.services.rebuild import Rebuilt, rebuild_totals
from app.modules.gam.internal.services.repair import enqueue as enqueue_repair
from app.modules.gam.internal.services.repair import register_answer_loader
from app.modules.gam.internal.services.replay import answer_outcome
from app.modules.gam.internal.services.session_rewards import (
    answers_xp,
    record_correction_rewards,
    record_session_completed,
    session_xp,
)
from app.modules.gam.internal.services.session_rewards import enqueue as enqueue_session_reward
from app.modules.gam.internal.services.summary import get_streak, get_summary
from app.modules.gam.internal.services.summary import small as summary_small

CODE = "GAM"
SCHEMA = "rewards"

__all__ = ["CODE", "SCHEMA", "AnswerRewardContext", "CorrectionRewardContext", "GoalView", "NearbyAnswer",
           "NotebookTransition", "Rebuilt", "RewardOutcome", "SessionReward",
           "SessionRewardContext", "StreakView", "answer_outcome", "answers_xp", "audit_user", "enqueue_repair",
           "enqueue_session_reward", "get_streak", "get_summary", "job_handlers",
           "periodic_jobs", "rebuild_totals", "record_answer_rewards", "record_correction_rewards",
           "record_session_completed", "register_answer_loader", "reward_keys", "routers",
           "session_xp", "summary_small"]  # fmt: skip


def routers() -> list[Any]:
    from app.modules.gam.internal.routes import admin, boards, friends, rewards

    return [rewards.router, boards.router, friends.router, admin.router]


def job_handlers() -> dict[str, Any]:
    from app.modules.gam.internal.boards import rebuild, rollover
    from app.modules.gam.internal.services import (
        flags,
        reminders,
        repair,
        session_rewards,
        settle_job,
    )

    return {
        reminders.SCHEDULE_KIND: reminders.schedule,
        reminders.SEND_KIND: reminders.send,
        flags.MEMBER_KIND: flags.handle_member,
        rebuild.KIND: rebuild.handle,
        rollover.KIND: rollover.handle,
        settle_job.KIND: settle_job.handle,
        repair.KIND: repair.handle,
        session_rewards.KIND: session_rewards.handle,
    }


def periodic_jobs() -> list[Any]:
    from app.modules.gam.internal.boards import rollover
    from app.modules.gam.internal.services import reminders, settle_job

    return [settle_job.PERIODIC, rollover.PERIODIC, reminders.PERIODIC]
