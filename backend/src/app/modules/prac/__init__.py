"""PRAC (practice): practice sessions and answers. Public API of the module.

Other modules import only from here. Build 3 step 2 adds sessions: start (eight kinds, one
``NextQuestionPolicy``), read and abandon. Step 3 adds answers (idempotent save, effective
time, the Mistake Notebook) and registers the QUESTIONS quota recount with PAY. Step 6 wires
ANL, GAM (in a savepoint) and the ``answer.recorded`` event into the answer transaction and
registers the reward-context loader for ``gam.repair_from_answer``. Step 11 adds key-correction
rescoring: the ``prac.rescoring`` consumer of ``correction.created`` (registered on import)
and the ``prac.rescore_correction`` and ``prac.rescore_notify`` jobs. No rescoring function is
exported (R-03).
"""

from __future__ import annotations

from typing import Any

from app.modules.prac.internal.jobs import rescore_correction as _rescoring

CODE = "PRAC"
SCHEMA = "practice"


def startup() -> None:
    """Hooks other modules call back into: the PAY quota recount, the GAM reward repair,
    PLAN's answer hours and ANL's rebuild audit. Idempotent."""
    from app.modules import anl, gam, pay, plan
    from app.modules.prac.internal.repositories.hours import study_hours
    from app.modules.prac.internal.services import anl_facts, audit, reward_context
    from app.modules.prac.internal.services.history import answers_between

    pay.register_recounter(pay.QuotaFeature.QUESTIONS, answers_between)
    gam.register_answer_loader(reward_context.load)
    plan.set_answer_hours(study_hours)
    anl.register_audit_source(anl_facts.facts, audit.check)


def routers() -> list[Any]:
    from app.modules.prac.internal.routes import answers, home, personal, sessions

    return [sessions.router, answers.router, home.router, personal.router]


def job_handlers() -> dict[str, Any]:
    return {_rescoring.KIND: _rescoring.handle, _rescoring.NOTIFY_KIND: _rescoring.notify}


__all__ = ["CODE", "SCHEMA", "job_handlers", "routers", "startup"]
