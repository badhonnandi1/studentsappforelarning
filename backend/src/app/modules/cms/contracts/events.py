"""Events CMS publishes through the outbox (06 §C.7): an assignment nobody could take, and an
error report past its triage or resolution SLA (step 9)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

ASSIGNMENT_UNASSIGNED = "cms.assignment_unassigned"
SLA_BREACHED = "cms.sla_breached"


class AssignmentUnassigned(BaseModel):
    """No eligible person was found, so the assignment waits in the subject's pool for a lead
    (06 §E ``test_assignment.py``: "an alert event"). ``aggregate_id`` is the assignment."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID | None
    kind: str
    subject_node_id: uuid.UUID


class SlaBreached(BaseModel):
    """An error report passed a due time (``sla``: ``triage`` or ``resolve``) while still open
    (or, for resolve, triaged). For alerting; each breach is emitted once.
    ``aggregate_id`` is the report."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID
    subject_node_id: uuid.UUID
    sla: Literal["triage", "resolve"]
    due_at: datetime


register_payload(ASSIGNMENT_UNASSIGNED, 1, AssignmentUnassigned)
register_payload(SLA_BREACHED, 1, SlaBreached)
