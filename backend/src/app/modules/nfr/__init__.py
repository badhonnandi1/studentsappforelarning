"""NFR (platform): platform-wide services: jobs, outbox, idempotency, runtime config, search.

Public API of the module. Other modules import only from here and from ``contracts``.
"""

from __future__ import annotations

from typing import Any

from app.modules.nfr.contracts.events import EventEnvelope, register_payload
from app.modules.nfr.contracts.jobs import DeadLetterAware, JobContext, JobHandler
from app.modules.nfr.contracts.search import SearchDoc, SearchFilter, SearchHit, SearchPage
from app.modules.nfr.internal.search.documents import index_documents, set_document_status
from app.modules.nfr.internal.search.query import search_questions
from app.modules.nfr.internal.services.consumer import consumer
from app.modules.nfr.internal.services.enqueue import enqueue
from app.modules.nfr.internal.services.idempotency import Idem, idempotent
from app.modules.nfr.internal.services.once import claim_once
from app.modules.nfr.internal.services.process import (
    RelayTarget,
    missing_handlers,
    run_worker_process,
    unknown_queues,
)
from app.modules.nfr.internal.services.publish import make_event, publish
from app.modules.nfr.internal.services.runtime_config import (
    get_value as get_runtime_flag,
)
from app.modules.nfr.internal.services.runtime_config import (
    invalidate as invalidate_runtime_config,
)
from app.modules.nfr.internal.services.runtime_config import (
    require_enabled,
)
from app.modules.nfr.internal.services.runtime_config import (
    set_value as set_runtime_value,
)
from app.modules.nfr.internal.services.scheduler import (
    Periodic,
    daily_dhaka,
    every_minutes,
    hourly,
    periodic_kinds,
    register_periodic,
    weekly_dhaka,
)

CODE = "NFR"
SCHEMA = "platform"

__all__ = [
    "CODE",
    "SCHEMA",
    "DeadLetterAware",
    "EventEnvelope",
    "Idem",
    "JobContext",
    "JobHandler",
    "Periodic",
    "RelayTarget",
    "SearchDoc",
    "SearchFilter",
    "SearchHit",
    "SearchPage",
    "claim_once",
    "consumer",
    "daily_dhaka",
    "enqueue",
    "every_minutes",
    "get_runtime_flag",
    "hourly",
    "idempotent",
    "index_documents",
    "invalidate_runtime_config",
    "job_handlers",
    "make_event",
    "missing_handlers",
    "periodic_kinds",
    "publish",
    "register_payload",
    "register_periodic",
    "require_enabled",
    "routers",
    "run_worker_process",
    "search_questions",
    "set_document_status",
    "set_runtime_value",
    "unknown_queues",
    "weekly_dhaka",
]


def routers() -> list[Any]:
    from app.modules.nfr.internal.routes.config import router
    from app.modules.nfr.internal.routes.events import router as events_router
    from app.modules.nfr.internal.routes.uploads import router as uploads_router

    return [router, uploads_router, events_router]


def job_handlers() -> dict[str, JobHandler]:
    from app.modules.nfr.internal.jobs import partition_maintenance, retention, telemetry_flush
    from app.modules.nfr.internal.services.consumer import consumer_job_handlers

    return {
        "platform.partition.maintain": partition_maintenance.handle,
        "platform.retention.purge": retention.handle,
        telemetry_flush.KIND: telemetry_flush.handle,
        **consumer_job_handlers(),
    }
