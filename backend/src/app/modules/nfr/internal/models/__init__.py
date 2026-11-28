"""Platform ORM models (imported by ``registry.load_models``)."""

from app.modules.nfr.internal.models.config import IdempotencyKey, RuntimeConfig
from app.modules.nfr.internal.models.outbox import OutboxEvent, RelayCheckpoint
from app.modules.nfr.internal.models.queue import DeadJob, Job, ProcessedEvent
from app.modules.nfr.internal.models.search import SearchDocument

__all__ = [
    "DeadJob",
    "IdempotencyKey",
    "Job",
    "OutboxEvent",
    "ProcessedEvent",
    "RelayCheckpoint",
    "RuntimeConfig",
    "SearchDocument",
]
