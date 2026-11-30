"""CMS (cms): the content authoring workflow. Public API of the module.

CMS owns the workflow (states, blind verification, assignments, drafts); QB owns the question
rows, and CMS changes them only through ``qb.set_status`` in its own transaction.
``create_error_report`` files a student error report in the caller's transaction (the student
route is B3).

Corrections (B3, CMS-04a): the ``cms.corrections`` consumer of ``question.corrected`` opens a
correction and emits ``correction.created``; PRAC rescoring reports back through
``rescoring.progress`` and ``rescoring.completed`` (the ``cms.rescoring`` consumer). Both
consumers register on import.
"""

from __future__ import annotations

from typing import Any

from app.modules.cms.contracts import events  # noqa: F401 - registers the payloads
from app.modules.cms.internal.rescoring import consumer as _corrections  # noqa: F401
from app.modules.cms.internal.rescoring import progress as _rescoring  # noqa: F401
from app.modules.cms.internal.services.error_reports import create_error_report

CODE = "CMS"
SCHEMA = "cms"

__all__ = ["CODE", "SCHEMA", "create_error_report", "job_handlers", "periodic_jobs", "routers"]


def routers() -> list[Any]:
    from app.modules.cms.internal.routes import (
        admin_corrections,
        admin_imports,
        admin_media,
        admin_queues,
        admin_search,
        admin_workflow,
    )

    return [admin_search.router, admin_workflow.router, admin_queues.router, admin_imports.router,
            admin_media.router, admin_corrections.router]  # fmt: skip


def job_handlers() -> dict[str, Any]:
    from app.modules.cms.internal.jobs import imports, rebalance, sla_check

    return {rebalance.KIND: rebalance.handle, sla_check.KIND: sla_check.handle, **imports.HANDLERS}


def periodic_jobs() -> list[Any]:
    from app.modules.cms.internal.jobs import rebalance, sla_check

    return [rebalance.PERIODIC, sla_check.PERIODIC]
