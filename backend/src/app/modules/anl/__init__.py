"""ANL (analytics): progress projections, the dashboard, readiness and weak areas. Public API.

Other modules import only from here.

- ``record_answer(session, fact)``: inside the answer transaction (PRAC wires it in step 6);
  increments ``topic_progress`` for the primary node and every ancestor, and ``daily_study``.
- ``rebuild_user(session, user, enrolment, facts, compare=False)``: the same deltas folded in
  memory; PRAC supplies the facts because ANL never reads ``practice``.
- ``apply_rescore(session, user, enrolment, facts)``: the rebuild after a key correction.
- ``get_progress(session, user, enrolment, nodes) -> ProgressRead``: chapter coverage and the
  weakest topics, for the home path and the "tomorrow" card.
- ``register_audit_source(facts, check)``: PRAC's facts and projection check for the weekly
  ``anl.audit.sample`` (1% rebuilt in memory and compared; ``rebuild_audits``).
- ``routers()``: the dashboard and weak areas; ``job_handlers()``, ``periodic_jobs()``.
"""

from __future__ import annotations

from typing import Any

from app.modules.anl.contracts import events as _events  # noqa: F401  (registers payloads)
from app.modules.anl.contracts.facts import AnswerFact, Outcome
from app.modules.anl.internal.jobs.audit import register_source as register_audit_source
from app.modules.anl.internal.services.progress_read import ProgressRead, get_progress
from app.modules.anl.internal.services.rebuild import apply_rescore, rebuild_user
from app.modules.anl.internal.services.record import record_answer

CODE = "ANL"
SCHEMA = "analytics"


def routers() -> list[Any]:
    from app.modules.anl.internal.routes import progress

    return [progress.router]


def job_handlers() -> dict[str, Any]:
    from app.modules.anl.internal.jobs import audit

    return {audit.KIND: audit.handle}


def periodic_jobs() -> list[Any]:
    from app.modules.anl.internal.jobs import audit

    return [audit.PERIODIC]


__all__ = [
    "CODE",
    "SCHEMA",
    "AnswerFact",
    "Outcome",
    "ProgressRead",
    "apply_rescore",
    "get_progress",
    "job_handlers",
    "periodic_jobs",
    "rebuild_user",
    "record_answer",
    "register_audit_source",
    "routers",
]  # fmt: skip
