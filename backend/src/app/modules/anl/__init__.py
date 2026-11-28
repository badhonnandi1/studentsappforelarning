"""ANL (analytics): progress projections, the dashboard, readiness and weak areas. Public API.

Other modules import only from here.

- ``record_answer(session, fact)``: inside the answer transaction (PRAC wires it in step 6);
  increments ``topic_progress`` for the primary node and every ancestor, and ``daily_study``.
- ``rebuild_user(session, user, enrolment, facts, compare=False)``: the same deltas folded in
  memory; PRAC supplies the facts because ANL never reads ``practice``.
- ``apply_rescore(session, user, enrolment, facts)``: the rebuild after a key correction.
- ``get_progress(session, user, enrolment, nodes) -> ProgressRead``: chapter coverage and the
  weakest topics, for the home path and the "tomorrow" card.
- ``routers()``: the dashboard and weak areas.
"""

from __future__ import annotations

from typing import Any

from app.modules.anl.contracts.facts import AnswerFact, Outcome
from app.modules.anl.internal.services.progress_read import ProgressRead, get_progress
from app.modules.anl.internal.services.rebuild import apply_rescore, rebuild_user
from app.modules.anl.internal.services.record import record_answer

CODE = "ANL"
SCHEMA = "analytics"


def routers() -> list[Any]:
    from app.modules.anl.internal.routes import progress

    return [progress.router]


__all__ = [
    "CODE",
    "SCHEMA",
    "AnswerFact",
    "Outcome",
    "ProgressRead",
    "apply_rescore",
    "get_progress",
    "rebuild_user",
    "record_answer",
    "routers",
]  # fmt: skip
