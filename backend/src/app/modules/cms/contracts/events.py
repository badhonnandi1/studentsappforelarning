"""Events CMS publishes through the outbox (06 §C.7). ``cms.sla_breached`` comes with error
reports (step 9)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

ASSIGNMENT_UNASSIGNED = "cms.assignment_unassigned"


class AssignmentUnassigned(BaseModel):
    """No eligible person was found, so the assignment waits in the subject's pool for a lead
    (06 §E ``test_assignment.py``: "an alert event"). ``aggregate_id`` is the assignment."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID | None
    kind: str
    subject_node_id: uuid.UUID


register_payload(ASSIGNMENT_UNASSIGNED, 1, AssignmentUnassigned)
