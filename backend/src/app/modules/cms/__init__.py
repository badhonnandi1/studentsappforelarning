"""CMS (cms): the content authoring workflow. Public API of the module.

CMS owns the workflow (states, blind verification, assignments, drafts); QB owns the question
rows, and CMS changes them only through ``qb.set_status`` in its own transaction. Step 9 adds
``create_error_report`` (06 §C.3).
"""

from __future__ import annotations

from typing import Any

from app.modules.cms.contracts import events  # noqa: F401 - registers the payloads

CODE = "CMS"
SCHEMA = "cms"

__all__ = ["CODE", "SCHEMA", "job_handlers", "periodic_jobs", "routers"]


def routers() -> list[Any]:
    from app.modules.cms.internal.routes import (
        admin_imports,
        admin_queues,
        admin_search,
        admin_workflow,
    )

    return [admin_search.router, admin_workflow.router, admin_queues.router, admin_imports.router]


def job_handlers() -> dict[str, Any]:
    from app.modules.cms.internal.jobs import imports, rebalance

    return {rebalance.KIND: rebalance.handle, **imports.HANDLERS}


def periodic_jobs() -> list[Any]:
    from app.modules.cms.internal.jobs import rebalance

    return [rebalance.PERIODIC]
