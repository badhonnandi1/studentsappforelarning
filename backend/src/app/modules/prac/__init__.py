"""PRAC (practice): practice sessions and answers. Public API of the module.

Other modules import only from here. Build 3 step 2 adds sessions: start (eight kinds, one
``NextQuestionPolicy``), read and abandon. Step 3 adds answers (idempotent save, effective
time, the Mistake Notebook) and registers the QUESTIONS quota recount with PAY. Step 6 wires
ANL, GAM (in a savepoint) and the ``answer.recorded`` event into the answer transaction and
registers the reward-context loader for ``gam.repair_from_answer``.
"""

from __future__ import annotations

from typing import Any

CODE = "PRAC"
SCHEMA = "practice"


def startup() -> None:
    """Hooks other modules call back into: the PAY quota recount, the GAM reward repair and
    PLAN's answer hours. Idempotent."""
    from app.modules import gam, pay, plan
    from app.modules.prac.internal.repositories.hours import study_hours
    from app.modules.prac.internal.services import reward_context
    from app.modules.prac.internal.services.history import answers_between

    pay.register_recounter(pay.QuotaFeature.QUESTIONS, answers_between)
    gam.register_answer_loader(reward_context.load)
    plan.set_answer_hours(study_hours)


def routers() -> list[Any]:
    from app.modules.prac.internal.routes import answers, home, personal, sessions

    return [sessions.router, answers.router, home.router, personal.router]


__all__ = ["CODE", "SCHEMA", "routers", "startup"]
