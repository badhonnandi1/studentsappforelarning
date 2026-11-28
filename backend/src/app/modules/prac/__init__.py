"""PRAC (practice): practice sessions and answers. Public API of the module.

Other modules import only from here. Build 3 step 2 adds sessions: start (eight kinds, one
``NextQuestionPolicy``), read and abandon. Step 3 adds answers (idempotent save, effective
time, the Mistake Notebook) and registers the QUESTIONS quota recount with PAY.
"""

from __future__ import annotations

from typing import Any

CODE = "PRAC"
SCHEMA = "practice"


def wire() -> None:
    """Hooks other modules call back into: the PAY quota recount. Idempotent."""
    from app.modules import pay
    from app.modules.prac.internal.services.history import answers_between

    pay.register_recounter(pay.QuotaFeature.QUESTIONS, answers_between)


def routers() -> list[Any]:
    from app.modules.prac.internal.routes import answers, sessions

    wire()
    return [sessions.router, answers.router]


__all__ = ["CODE", "SCHEMA", "routers", "wire"]
