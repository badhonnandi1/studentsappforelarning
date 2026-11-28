"""Events CMS publishes through the outbox (06 §C.7): an assignment nobody could take, and an
error report past its triage or resolution SLA (step 9). From B3, ``correction.created`` starts
practice rescoring, and ``rescoring.progress`` and ``rescoring.completed`` come back from the
rescoring job (07 §C.1 step 11). They are defined here so that CMS never imports PRAC (R-03).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

ASSIGNMENT_UNASSIGNED = "cms.assignment_unassigned"
SLA_BREACHED = "cms.sla_breached"
CORRECTION_CREATED = "correction.created"
RESCORING_PROGRESS = "rescoring.progress"
RESCORING_COMPLETED = "rescoring.completed"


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


class CorrectionCreated(BaseModel):
    """A key correction to rescore. ``aggregate_id`` is the correction."""

    model_config = ConfigDict(extra="forbid")

    correction_id: uuid.UUID
    question_id: uuid.UUID
    old_version_id: uuid.UUID
    new_version_id: uuid.UUID


class RescoringProgress(BaseModel):
    """After each batch; the counts are cumulative, so a redelivered or late event never moves
    them backwards. ``cursor`` is where the next batch starts."""

    model_config = ConfigDict(extra="forbid")

    correction_id: uuid.UUID
    processed: int
    changed: int
    total_estimate: int | None
    cursor: dict[str, object]


class RescoringCompleted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correction_id: uuid.UUID
    processed: int
    changed: int
    affected_users: int


register_payload(ASSIGNMENT_UNASSIGNED, 1, AssignmentUnassigned)
register_payload(CORRECTION_CREATED, 1, CorrectionCreated)
register_payload(RESCORING_PROGRESS, 1, RescoringProgress)
register_payload(RESCORING_COMPLETED, 1, RescoringCompleted)
register_payload(SLA_BREACHED, 1, SlaBreached)
